"""Configuration: fee items, the fees settings, fee structures, and the
accounting journals and income accounts configuration picks from (the fees
routes offer them, so a bursar needs no accounting grant)."""

from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session

from api.v1.accounting.models import Account, AccountType, Journal, JournalType
from api.v1.school.models import SchAcademicYear, SchGradeLevel, SchProgramme, SchTerm
from core.db import safe_commit
from core.email_settings import (
    FEES_BILLS,
    FEES_RECEIPTS,
    FEES_REMINDERS,
    email_enabled,
)
from core.search import ilike_any
from core.sorting import apply_sort
from core.validators import field_error, name_taken, normalize_name

from ..models import (
    FeeBillLine,
    FeeDiscount,
    FeeItem,
    FeeSettings,
    FeeStructure,
    FeeStructureLine,
    FeeStudentOption,
)
from ..schemas import (
    AccountOption,
    BulkDeleteFailure,
    BulkDeleteResult,
    EmailSwitches,
    FeeItemIn,
    FeeItemOut,
    FeeItemPatch,
    JournalOption,
    SettingsIn,
    SettingsOut,
    StructureCopyIn,
    StructureIn,
    StructureLineOut,
    StructureListItem,
    StructureOut,
    YearCopyDone,
    YearCopyIn,
    YearCopyItem,
    YearCopyPreview,
    YearCopyResult,
    YearCopySkipped,
)
from .common import (
    ZERO,
    conflict,
    currency,
    f2,
    fmt_money,
    get_or_404,
    get_or_422,
    get_settings_row,
    post_note,
    q2,
    ref,
)

#: Journals a payment can be recorded in.
PAYMENT_JOURNAL_TYPES = (JournalType.cash, JournalType.bank)

STRUCTURE_SORT_COLUMNS = {
    "year": SchAcademicYear.start_date,
    "grade_level": SchGradeLevel.sequence,
    "programme": func.lower(SchProgramme.name),
}


# ── Options ───────────────────────────────────────────────────────────────────


def journal_option(j: Journal) -> JournalOption:
    jtype = j.type.value if hasattr(j.type, "value") else str(j.type)
    return JournalOption(id=j.id, name=j.name, code=j.code, type=jtype)


def account_option(a: Account) -> AccountOption:
    return AccountOption(id=a.id, code=a.code, name=a.name)


def journal_options(
    db: Session, *, company_id: UUID, kind: str | None = None
) -> list[JournalOption]:
    """``kind``: ``sales`` (for bills) or ``payment`` (cash and bank: where
    a payment can be recorded); blank: both."""
    query = db.query(Journal).filter(Journal.company_id == company_id)
    if kind == "sales":
        query = query.filter(Journal.type == JournalType.sales)
    elif kind == "payment":
        query = query.filter(Journal.type.in_(PAYMENT_JOURNAL_TYPES))
    else:
        query = query.filter(
            Journal.type.in_((JournalType.sales, *PAYMENT_JOURNAL_TYPES))
        )
    return [journal_option(j) for j in query.order_by(func.lower(Journal.name)).all()]


def income_account_options(db: Session, *, company_id: UUID) -> list[AccountOption]:
    rows = (
        db.query(Account)
        .filter(
            Account.company_id == company_id,
            Account.type == AccountType.income,
            Account.is_active.is_(True),
        )
        .order_by(Account.code)
        .all()
    )
    return [account_option(a) for a in rows]


# ── Settings ──────────────────────────────────────────────────────────────────


def _settings_out(db: Session, row: FeeSettings, company_id: UUID) -> SettingsOut:
    return SettingsOut(
        sales_journal=journal_option(row.sales_journal) if row.sales_journal else None,
        payment_journals=[journal_option(j) for j in row.payment_journals],
        due_days=row.due_days,
        reminders_enabled=row.reminders_enabled,
        reminder_first_after_days=row.reminder_first_after_days,
        reminder_repeat_days=row.reminder_repeat_days,
        reminder_max_count=row.reminder_max_count,
        currency=currency(db, company_id),
        emails=EmailSwitches(
            bills=email_enabled(FEES_BILLS, company_id, db=db),
            receipts=email_enabled(FEES_RECEIPTS, company_id, db=db),
            reminders=email_enabled(FEES_REMINDERS, company_id, db=db),
        ),
    )


def get_settings(db: Session, *, company_id: UUID) -> SettingsOut:
    row = get_settings_row(db, company_id)
    out = _settings_out(db, row, company_id)
    db.commit()
    return out


def update_settings(db: Session, data: SettingsIn, *, company_id: UUID) -> SettingsOut:
    row = get_settings_row(db, company_id)
    if data.sales_journal_id is not None:
        journal = get_or_422(
            db,
            Journal,
            data.sales_journal_id,
            company_id=company_id,
            label="Journal",
            field="sales_journal_id",
        )
        if journal.type != JournalType.sales:
            raise field_error(
                "sales_journal_id", f"{journal.name} is not a sales journal."
            )
        if journal.default_debit_account_id is None:
            raise field_error(
                "sales_journal_id",
                f"{journal.name} has no receivable account (its default debit "
                "account). Set one in Accounting first.",
            )
    journals: list[Journal] = []
    for journal_id in dict.fromkeys(data.payment_journal_ids):
        journal = get_or_422(
            db,
            Journal,
            journal_id,
            company_id=company_id,
            label="Journal",
            field="payment_journal_ids",
        )
        if journal.type not in PAYMENT_JOURNAL_TYPES:
            raise field_error(
                "payment_journal_ids",
                f"{journal.name} is not a cash or bank journal.",
            )
        if journal.default_debit_account_id is None:
            raise field_error(
                "payment_journal_ids",
                f"{journal.name} has no cash or bank account (its default debit "
                "account). Set one in Accounting first.",
            )
        journals.append(journal)
    row.sales_journal_id = data.sales_journal_id
    row.payment_journals = journals
    row.due_days = data.due_days
    row.reminders_enabled = data.reminders_enabled
    row.reminder_first_after_days = data.reminder_first_after_days
    row.reminder_repeat_days = data.reminder_repeat_days
    row.reminder_max_count = data.reminder_max_count
    safe_commit(db)
    db.refresh(row)
    return _settings_out(db, row, company_id)


# ── Fee items ─────────────────────────────────────────────────────────────────


def _usage(db: Session, ids: list[UUID]) -> dict[UUID, int]:
    if not ids:
        return {}
    counts: dict[UUID, int] = defaultdict(int)
    for model in (FeeStructureLine, FeeStudentOption, FeeDiscount, FeeBillLine):
        for item_id, n in (
            db.query(model.fee_item_id, func.count(model.id))
            .filter(model.fee_item_id.in_(ids))
            .group_by(model.fee_item_id)
            .all()
        ):
            counts[item_id] += n
    return counts


def _item_out(row: FeeItem, usage: int) -> FeeItemOut:
    return FeeItemOut(
        id=row.id,
        name=row.name,
        income_account=account_option(row.income_account),
        description=row.description,
        is_active=row.is_active,
        usage_count=usage,
    )


def list_items(
    db: Session,
    *,
    company_id: UUID,
    include_inactive: bool = False,
    q: str | None = None,
) -> list[FeeItemOut]:
    query = db.query(FeeItem).filter(FeeItem.company_id == company_id)
    if not include_inactive:
        query = query.filter(FeeItem.is_active.is_(True))
    cond = ilike_any(q, FeeItem.name, FeeItem.description)
    if cond is not None:
        query = query.filter(cond)
    rows = query.order_by(func.lower(FeeItem.name), FeeItem.id).all()
    usage = _usage(db, [r.id for r in rows])
    return [_item_out(r, usage.get(r.id, 0)) for r in rows]


def _income_account(db: Session, account_id: UUID, company_id: UUID) -> Account:
    account = get_or_422(
        db,
        Account,
        account_id,
        company_id=company_id,
        label="Account",
        field="income_account_id",
    )
    if account.type != AccountType.income:
        raise field_error(
            "income_account_id",
            f"{account.code} {account.name} is not an income account.",
        )
    if not account.is_active:
        raise field_error(
            "income_account_id",
            f"{account.code} {account.name} is archived and can't be used.",
        )
    return account


def _check_item_name(
    db: Session, name: str, company_id: UUID, exclude_id: UUID | None = None
) -> None:
    if name_taken(
        db,
        FeeItem.name,
        name,
        scope=(FeeItem.company_id == company_id,),
        exclude_id=exclude_id,
        id_column=FeeItem.id,
    ):
        raise field_error("name", f"A fee item named '{name}' already exists.")


def create_item(db: Session, data: FeeItemIn, *, company_id: UUID) -> FeeItemOut:
    name = normalize_name(data.name)
    if not name:
        raise field_error("name", "Name is required.")
    _check_item_name(db, name, company_id)
    _income_account(db, data.income_account_id, company_id)
    row = FeeItem(
        company_id=company_id,
        name=name,
        income_account_id=data.income_account_id,
        description=data.description,
        is_active=data.is_active,
    )
    db.add(row)
    safe_commit(db)
    db.refresh(row)
    return _item_out(row, 0)


def update_item(
    db: Session, item_id: UUID, data: FeeItemPatch, *, company_id: UUID
) -> FeeItemOut:
    row = get_or_404(db, FeeItem, item_id, company_id=company_id, label="Fee item")
    values = data.model_dump(exclude_unset=True)
    if "name" in values:
        name = normalize_name(values["name"])
        if not name:
            raise field_error("name", "Name is required.")
        _check_item_name(db, name, company_id, exclude_id=row.id)
        row.name = name
    if values.get("income_account_id") is not None:
        _income_account(db, values["income_account_id"], company_id)
        row.income_account_id = values["income_account_id"]
    if "description" in values:
        row.description = values["description"]
    if values.get("is_active") is not None:
        row.is_active = values["is_active"]
    safe_commit(db)
    db.refresh(row)
    return _item_out(row, _usage(db, [row.id]).get(row.id, 0))


def _item_in_use(db: Session, row: FeeItem) -> str | None:
    lines = (
        db.query(func.count(FeeStructureLine.id))
        .filter(FeeStructureLine.fee_item_id == row.id)
        .scalar()
    )
    if lines:
        return (
            f"{row.name} is on {lines} fee structure line"
            f"{'s' if lines != 1 else ''}. Make it inactive instead."
        )
    billed = (
        db.query(func.count(func.distinct(FeeBillLine.bill_id)))
        .filter(FeeBillLine.fee_item_id == row.id)
        .scalar()
    )
    if billed:
        return (
            f"{row.name} is on {billed} bill{'s' if billed != 1 else ''}. "
            "Make it inactive instead."
        )
    others = _usage(db, [row.id]).get(row.id, 0)
    if others:
        return (
            f"{row.name} is used by students' optional items or discounts. "
            "Make it inactive instead."
        )
    return None


def delete_item(db: Session, item_id: UUID, *, company_id: UUID) -> None:
    row = get_or_404(db, FeeItem, item_id, company_id=company_id, label="Fee item")
    reason = _item_in_use(db, row)
    if reason:
        raise conflict(reason)
    db.delete(row)
    safe_commit(db)


def bulk_delete_items(
    db: Session, ids: list[UUID], *, company_id: UUID
) -> BulkDeleteResult:
    deleted = 0
    failed: list[BulkDeleteFailure] = []
    for item_id in dict.fromkeys(ids):
        row = (
            db.query(FeeItem)
            .filter(FeeItem.id == item_id, FeeItem.company_id == company_id)
            .first()
        )
        if row is None:
            failed.append(
                BulkDeleteFailure(id=item_id, label="Fee item", reason="Not found.")
            )
            continue
        reason = _item_in_use(db, row)
        if reason:
            failed.append(BulkDeleteFailure(id=row.id, label=row.name, reason=reason))
            continue
        db.delete(row)
        deleted += 1
    safe_commit(db)
    return BulkDeleteResult(deleted=deleted, failed=failed)


# ── Fee structures ────────────────────────────────────────────────────────────


def _base_per_term(row: FeeStructure) -> Decimal:
    return sum(
        (
            Decimal(line.amount)
            for line in row.lines
            if line.term_id is None
            and not line.is_optional
            and not line.new_students_only
        ),
        ZERO,
    )


def _structure_list_item(row: FeeStructure) -> StructureListItem:
    return StructureListItem(
        id=row.id,
        title=row.title,
        academic_year=ref(row.academic_year),
        grade_level=ref(row.grade_level),
        programme=ref(row.programme),
        notes=row.notes,
        line_count=len(row.lines),
        base_per_term=f2(_base_per_term(row)),
    )


def structure_out(row: FeeStructure) -> StructureOut:
    base = _structure_list_item(row)
    return StructureOut(
        **base.model_dump(),
        lines=[
            StructureLineOut(
                id=line.id,
                fee_item=ref(line.fee_item),
                amount=f2(line.amount),
                term=ref(line.term),
                new_students_only=line.new_students_only,
                is_optional=line.is_optional,
            )
            for line in row.lines
        ],
    )


def structures_query(
    db: Session,
    *,
    company_id: UUID,
    q: str | None = None,
    academic_year_id: UUID | None = None,
    grade_level_id: UUID | None = None,
    programme_id: UUID | None = None,
    sort: str | None = None,
):
    query = (
        db.query(FeeStructure)
        .join(SchAcademicYear, SchAcademicYear.id == FeeStructure.academic_year_id)
        .join(SchGradeLevel, SchGradeLevel.id == FeeStructure.grade_level_id)
        .outerjoin(SchProgramme, SchProgramme.id == FeeStructure.programme_id)
        .filter(FeeStructure.company_id == company_id)
    )
    if academic_year_id:
        query = query.filter(FeeStructure.academic_year_id == academic_year_id)
    if grade_level_id:
        query = query.filter(FeeStructure.grade_level_id == grade_level_id)
    if programme_id:
        query = query.filter(FeeStructure.programme_id == programme_id)
    cond = ilike_any(
        q,
        SchGradeLevel.name,
        SchProgramme.name,
        SchAcademicYear.name,
        FeeStructure.notes,
    )
    if cond is not None:
        query = query.filter(cond)
    return apply_sort(
        query,
        sort,
        STRUCTURE_SORT_COLUMNS,
        default=[SchAcademicYear.start_date.desc(), SchGradeLevel.sequence],
        tiebreak=FeeStructure.id,
    )


def decorate_structures(rows: list[FeeStructure]) -> list[StructureListItem]:
    return [_structure_list_item(r) for r in rows]


def get_structure(db: Session, structure_id: UUID, *, company_id: UUID) -> StructureOut:
    row = get_or_404(
        db, FeeStructure, structure_id, company_id=company_id, label="Fee structure"
    )
    return structure_out(row)


def _scope_taken(
    db: Session,
    *,
    company_id: UUID,
    year_id: UUID,
    level_id: UUID,
    programme_id: UUID | None,
    exclude_id: UUID | None = None,
) -> FeeStructure | None:
    query = db.query(FeeStructure).filter(
        FeeStructure.company_id == company_id,
        FeeStructure.academic_year_id == year_id,
        FeeStructure.grade_level_id == level_id,
    )
    if programme_id is None:
        query = query.filter(FeeStructure.programme_id.is_(None))
    else:
        query = query.filter(FeeStructure.programme_id == programme_id)
    if exclude_id is not None:
        query = query.filter(FeeStructure.id != exclude_id)
    return query.first()


def _check_lines(
    db: Session, data: StructureIn, *, company_id: UUID, year: SchAcademicYear
) -> tuple[dict[UUID, FeeItem], dict[UUID, SchTerm]]:
    """Every item active and the company's, every term in the structure's
    year, and an item at most once per term (a line for every term counts
    in each)."""
    items: dict[UUID, FeeItem] = {}
    terms: dict[UUID, SchTerm] = {}
    seen: dict[UUID, set] = defaultdict(set)
    for i, line in enumerate(data.lines):
        item = items.get(line.fee_item_id) or get_or_422(
            db,
            FeeItem,
            line.fee_item_id,
            company_id=company_id,
            label="Fee item",
            field=f"lines.{i}.fee_item_id",
        )
        if not item.is_active:
            raise field_error(
                f"lines.{i}.fee_item_id",
                f"Line {i + 1}: {item.name} is inactive and can't be used.",
            )
        items[item.id] = item
        if line.term_id is not None:
            term = terms.get(line.term_id) or get_or_422(
                db,
                SchTerm,
                line.term_id,
                company_id=company_id,
                label="Term",
                field=f"lines.{i}.term_id",
            )
            if term.academic_year_id != year.id:
                raise field_error(
                    f"lines.{i}.term_id",
                    f"Line {i + 1}: {term.name} is not a term of {year.name}.",
                )
            terms[term.id] = term
        used = seen[item.id]
        key = line.term_id or "all"
        clash = bool(used) if key == "all" else ("all" in used or key in used)
        if clash:
            raise field_error(
                f"lines.{i}.fee_item_id",
                f"Line {i + 1}: {item.name} is already on the structure for "
                + (
                    "that term."
                    if key != "all"
                    else "a term, so it can't also be billed every term."
                ),
            )
        used.add(key)
    return items, terms


def _validate_scope(
    db: Session, data: StructureIn, *, company_id: UUID, exclude_id: UUID | None = None
) -> tuple[SchAcademicYear, SchGradeLevel, SchProgramme | None]:
    year = get_or_422(
        db,
        SchAcademicYear,
        data.academic_year_id,
        company_id=company_id,
        label="Academic year",
        field="academic_year_id",
    )
    level = get_or_422(
        db,
        SchGradeLevel,
        data.grade_level_id,
        company_id=company_id,
        label="Grade level",
        field="grade_level_id",
    )
    programme = None
    if data.programme_id is not None:
        programme = get_or_422(
            db,
            SchProgramme,
            data.programme_id,
            company_id=company_id,
            label="Programme",
            field="programme_id",
        )
    taken = _scope_taken(
        db,
        company_id=company_id,
        year_id=year.id,
        level_id=level.id,
        programme_id=data.programme_id,
        exclude_id=exclude_id,
    )
    if taken is not None:
        what = f"{level.name}" + (f" · {programme.name}" if programme else "")
        raise field_error(
            "grade_level_id",
            f"{what} already has a fee structure for {year.name}.",
        )
    return year, level, programme


def _describe_lines(lines: list[tuple[str, Decimal, str, bool, bool]], cur: str) -> str:
    parts = []
    for name, amount, term, new_only, optional in lines:
        flags = [
            f for f, on in (("new students", new_only), ("optional", optional)) if on
        ]
        extra = f" ({', '.join(flags)})" if flags else ""
        parts.append(f"{name} {fmt_money(amount, cur)}, {term}{extra}")
    return "; ".join(parts) if parts else "none"


def _line_tuples(row: FeeStructure) -> list[tuple[str, Decimal, str, bool, bool]]:
    return [
        (
            line.fee_item.name if line.fee_item else "?",
            q2(line.amount),
            line.term.name if line.term else "every term",
            line.new_students_only,
            line.is_optional,
        )
        for line in row.lines
    ]


def _set_lines(row: FeeStructure, data: StructureIn, company_id: UUID) -> None:
    row.lines = [
        FeeStructureLine(
            company_id=company_id,
            fee_item_id=line.fee_item_id,
            amount=line.amount,
            term_id=line.term_id,
            new_students_only=line.new_students_only,
            is_optional=line.is_optional,
            sequence=(i + 1) * 10,
        )
        for i, line in enumerate(data.lines)
    ]


def create_structure(
    db: Session, data: StructureIn, *, company_id: UUID, actor_id: UUID | None
) -> StructureOut:
    year, _level, _programme = _validate_scope(db, data, company_id=company_id)
    _check_lines(db, data, company_id=company_id, year=year)
    row = FeeStructure(
        company_id=company_id,
        academic_year_id=data.academic_year_id,
        grade_level_id=data.grade_level_id,
        programme_id=data.programme_id,
        notes=data.notes,
    )
    _set_lines(row, data, company_id)
    db.add(row)
    safe_commit(db)
    db.refresh(row)
    cur = currency(db, company_id)
    post_note(
        db,
        res_model=FeeStructure.__chatter_model__,
        res_id=row.id,
        company_id=company_id,
        actor_id=actor_id,
        body=f"Fee structure created. Lines: {_describe_lines(_line_tuples(row), cur)}.",
    )
    db.refresh(row)
    return structure_out(row)


def update_structure(
    db: Session,
    structure_id: UUID,
    data: StructureIn,
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> StructureOut:
    row = get_or_404(
        db, FeeStructure, structure_id, company_id=company_id, label="Fee structure"
    )
    year, level, programme = _validate_scope(
        db, data, company_id=company_id, exclude_id=row.id
    )
    _check_lines(db, data, company_id=company_id, year=year)
    before_title = row.title
    before_lines = _line_tuples(row)
    row.academic_year_id = data.academic_year_id
    row.grade_level_id = data.grade_level_id
    row.programme_id = data.programme_id
    row.notes = data.notes
    _set_lines(row, data, company_id)
    safe_commit(db)
    db.refresh(row)
    db.expire(row, ["academic_year", "grade_level", "programme"])
    cur = currency(db, company_id)
    notes = []
    if row.title != before_title:
        notes.append(f"Applies to: {before_title} → {row.title}.")
    after_lines = _line_tuples(row)
    if after_lines != before_lines:
        notes.append(
            f"Lines: {_describe_lines(before_lines, cur)} → "
            f"{_describe_lines(after_lines, cur)}."
        )
    if notes:
        post_note(
            db,
            res_model=FeeStructure.__chatter_model__,
            res_id=row.id,
            company_id=company_id,
            actor_id=actor_id,
            body=" ".join(notes),
        )
        db.refresh(row)
    return structure_out(row)


def delete_structure(db: Session, structure_id: UUID, *, company_id: UUID) -> None:
    row = get_or_404(
        db, FeeStructure, structure_id, company_id=company_id, label="Fee structure"
    )
    db.delete(row)
    safe_commit(db)


def bulk_delete_structures(
    db: Session, ids: list[UUID], *, company_id: UUID
) -> BulkDeleteResult:
    deleted = 0
    failed: list[BulkDeleteFailure] = []
    for structure_id in dict.fromkeys(ids):
        row = (
            db.query(FeeStructure)
            .filter(
                FeeStructure.id == structure_id, FeeStructure.company_id == company_id
            )
            .first()
        )
        if row is None:
            failed.append(
                BulkDeleteFailure(
                    id=structure_id, label="Fee structure", reason="Not found."
                )
            )
            continue
        db.delete(row)
        deleted += 1
    safe_commit(db)
    return BulkDeleteResult(deleted=deleted, failed=failed)


def copy_structure(
    db: Session,
    structure_id: UUID,
    data: StructureCopyIn,
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> StructureOut:
    """The same lines for another academic year. A line for one term goes to
    the term with the same number in the target year."""
    src = get_or_404(
        db, FeeStructure, structure_id, company_id=company_id, label="Fee structure"
    )
    target = get_or_422(
        db,
        SchAcademicYear,
        data.academic_year_id,
        company_id=company_id,
        label="Academic year",
        field="academic_year_id",
    )
    if target.id == src.academic_year_id:
        raise field_error(
            "academic_year_id", "Pick a different academic year to copy to."
        )
    by_sequence = {t.sequence: t for t in target.terms}
    lines = []
    for line in src.lines:
        term_id = None
        if line.term is not None:
            twin = by_sequence.get(line.term.sequence)
            if twin is None:
                raise field_error(
                    "academic_year_id",
                    f"{target.name} has no term {line.term.sequence} for the "
                    f"{line.fee_item.name} line ({line.term.name}). Add the term "
                    "first.",
                )
            term_id = twin.id
        lines.append(
            {
                "fee_item_id": line.fee_item_id,
                "amount": line.amount,
                "term_id": term_id,
                "new_students_only": line.new_students_only,
                "is_optional": line.is_optional,
            }
        )
    payload = StructureIn(
        academic_year_id=target.id,
        grade_level_id=src.grade_level_id,
        programme_id=src.programme_id,
        notes=src.notes,
        lines=lines,
    )
    out = create_structure(db, payload, company_id=company_id, actor_id=actor_id)
    post_note(
        db,
        res_model=FeeStructure.__chatter_model__,
        res_id=src.id,
        company_id=company_id,
        actor_id=actor_id,
        body=f"Copied to {target.name}.",
    )
    return out


# ── Copying a whole year (the School year-end screen, step 4) ────────────────


def _year_copy_plan(
    db: Session, source: SchAcademicYear, target: SchAcademicYear, company_id: UUID
) -> list[dict]:
    """Each structure of ``source`` and whether it can be copied to
    ``target``: ``copy``, ``exists`` (a structure for the same grade level and
    programme is already there) or ``skip`` (a one-term line's term number
    is missing in ``target``)."""
    existing = {
        (s.grade_level_id, s.programme_id)
        for s in db.query(FeeStructure).filter(
            FeeStructure.company_id == company_id,
            FeeStructure.academic_year_id == target.id,
        )
    }
    sequences = {t.sequence for t in target.terms}
    rows = (
        db.query(FeeStructure)
        .join(SchGradeLevel, SchGradeLevel.id == FeeStructure.grade_level_id)
        .filter(
            FeeStructure.company_id == company_id,
            FeeStructure.academic_year_id == source.id,
        )
        .order_by(SchGradeLevel.sequence, FeeStructure.programme_id.isnot(None))
        .all()
    )
    plan = []
    for st in rows:
        item = {
            "structure_id": st.id,
            "name": st.grade_level.name
            + (f" · {st.programme.name}" if st.programme else ""),
            "lines": len(st.lines),
            "total": sum((line.amount for line in st.lines), Decimal("0")),
            "status": "copy",
            "reason": None,
        }
        if (st.grade_level_id, st.programme_id) in existing:
            item["status"] = "exists"
            item["reason"] = f"{target.name} already has a fee structure for it."
        else:
            missing = sorted(
                {
                    line.term.sequence
                    for line in st.lines
                    if line.term is not None and line.term.sequence not in sequences
                }
            )
            if missing:
                item["status"] = "skip"
                item["reason"] = (
                    f"{target.name} has no term "
                    + ", ".join(str(n) for n in missing)
                    + " for its one-term lines. Add the term first."
                )
        plan.append(item)
    return plan


def _two_years(
    db: Session, from_year_id: UUID, to_year_id: UUID, company_id: UUID
) -> tuple[SchAcademicYear, SchAcademicYear]:
    source = get_or_422(
        db,
        SchAcademicYear,
        from_year_id,
        company_id=company_id,
        label="Academic year",
        field="from_year_id",
    )
    target = get_or_422(
        db,
        SchAcademicYear,
        to_year_id,
        company_id=company_id,
        label="Academic year",
        field="to_year_id",
    )
    if target.id == source.id:
        raise field_error("to_year_id", "Pick a different academic year to copy to.")
    return source, target


def copy_year_preview(
    db: Session, from_year_id: UUID, to_year_id: UUID, *, company_id: UUID
) -> YearCopyPreview:
    source, target = _two_years(db, from_year_id, to_year_id, company_id)
    return YearCopyPreview(
        from_year=source.name,
        to_year=target.name,
        structures=[
            YearCopyItem(**item)
            for item in _year_copy_plan(db, source, target, company_id)
        ],
    )


def copy_year(
    db: Session, data: YearCopyIn, *, company_id: UUID, actor_id: UUID | None
) -> YearCopyResult:
    """Copy every structure of a year that has no twin in the target year."""
    source, target = _two_years(db, data.from_year_id, data.to_year_id, company_id)
    result = YearCopyResult()
    for item in _year_copy_plan(db, source, target, company_id):
        if item["status"] != "copy":
            result.skipped.append(
                YearCopySkipped(name=item["name"], reason=item["reason"])
            )
            continue
        out = copy_structure(
            db,
            item["structure_id"],
            StructureCopyIn(academic_year_id=target.id),
            company_id=company_id,
            actor_id=actor_id,
        )
        result.copied.append(YearCopyDone(structure_id=out.id, name=item["name"]))
    return result
