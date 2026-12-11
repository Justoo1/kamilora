"""Ranked match suggestions for the bank lines auto-match left open.

``auto_match_statement`` (services.py) reconciles a line only when exactly ONE
outstanding entry has the same amount within 7 days — the safe, silent case.
Everything it skips (two invoices for the same amount, a payment a fortnight
late, a fee taken off the amount) is left for a person. This module ranks the
likely entries for each such line and says why, so the person decides faster;
it never reconciles anything. The reconciliation screen shows the suggestions
(an exact-amount one can be matched in one click — the ordinary reconcile
call, by the person) and the AI Assistant reads them through the same route.

Scores are deterministic and explainable, out of 100:

- amount: same amount +50, within 2 % +15 (a bank fee), otherwise only
  considered when the memo names the entry;
- date: up to +20, falling to 0 at 30 days apart;
- partner: the line's partner +20, or the partner's name in the memo +10;
- reference: the entry's number or reference in the memo +30.

Money in must meet a debit to the bank account and money out a credit; the
wrong direction is never suggested.
"""

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from uuid import UUID

from sqlalchemy.orm import Session

from .models import AccountMove, AccountMoveLine, BankStatementLine, MoveState

MIN_SCORE = 30
PER_LINE = 3
_TOKEN = re.compile(r"[^a-z0-9]")


@dataclass
class Suggestion:
    move_line_id: UUID
    move_id: UUID
    move_ref: str
    date: date | None
    partner_name: str | None
    net_amount: Decimal
    score: int
    exact_amount: bool
    reasons: list[str] = field(default_factory=list)


def _norm(text: str | None) -> str:
    return _TOKEN.sub("", (text or "").lower())


def _score(
    line: BankStatementLine, aml: AccountMoveLine, partner_names: dict
) -> Suggestion | None:
    line_amount = Decimal(str(line.amount))
    net = Decimal(str(aml.debit)) - Decimal(str(aml.credit))
    if net == 0 or (net > 0) != (line_amount > 0):
        return None
    memo = _norm(f"{line.payment_ref or ''} {line.narration or ''}")
    move = aml.move
    reasons: list[str] = []
    score = 0

    mentioned = next(
        (
            ref
            for ref in (move.name, move.ref)
            if ref and len(_norm(ref)) >= 4 and _norm(ref) in memo
        ),
        None,
    )
    if mentioned:
        score += 30
        reasons.append(f"Memo mentions {mentioned}")

    exact = abs(net) == abs(line_amount)
    if exact:
        score += 50
        reasons.append("Same amount")
    elif abs(abs(net) - abs(line_amount)) <= abs(line_amount) * Decimal("0.02"):
        score += 15
        reasons.append(f"Amount differs by {abs(abs(net) - abs(line_amount)):.2f}")
    elif not mentioned:
        return None

    if move.date and line.date:
        days = abs((line.date - move.date).days)
        if days <= 30:
            score += round(20 * (1 - days / 30))
            reasons.append(
                "Same day"
                if days == 0
                else f"{days} day{'s' if days != 1 else ''} apart"
            )

    partner_name = partner_names.get(aml.partner_id)
    if line.partner_id and line.partner_id == aml.partner_id:
        score += 20
        reasons.append("Same partner")
    elif partner_name and len(_norm(partner_name)) >= 4 and _norm(partner_name) in memo:
        score += 10
        reasons.append(f"Memo names {partner_name}")

    if score < MIN_SCORE:
        return None
    return Suggestion(
        move_line_id=aml.id,
        move_id=move.id,
        move_ref=move.name or move.ref or "",
        date=move.date,
        partner_name=partner_name,
        net_amount=net,
        score=min(score, 100),
        exact_amount=exact,
        reasons=reasons,
    )


def suggest_matches(
    db: Session, statement_id: UUID, *, company_id: UUID, per_line: int = PER_LINE
) -> list[dict]:
    """For each unreconciled line of the statement, its best candidate
    entries, highest score first. Lines with none are listed with an empty
    list, so "nothing likely" is an answer too."""
    from api.v1.partners.models import Partner

    from .services import _require_bank_statement, _require_journal

    statement = _require_bank_statement(db, statement_id, company_id)
    journal = _require_journal(db, statement.journal_id, company_id)
    account_ids = {
        aid
        for aid in (journal.default_debit_account_id, journal.default_credit_account_id)
        if aid is not None
    }
    open_lines = [ln for ln in statement.lines if not ln.is_reconciled]
    if not account_ids or not open_lines:
        return [{"line_id": ln.id, "suggestions": []} for ln in open_lines]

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
    partner_ids = {aml.partner_id for aml in outstanding if aml.partner_id}
    partner_names = (
        dict(
            db.query(Partner.id, Partner.name).filter(Partner.id.in_(partner_ids)).all()
        )
        if partner_ids
        else {}
    )

    result = []
    for ln in sorted(open_lines, key=lambda x: (x.date, x.sequence)):
        scored = [
            s
            for aml in outstanding
            if (s := _score(ln, aml, partner_names)) is not None
        ]
        scored.sort(key=lambda s: (-s.score, s.date or date.min))
        result.append(
            {
                "line_id": ln.id,
                "date": ln.date,
                "amount": ln.amount,
                "payment_ref": ln.payment_ref,
                "suggestions": [s.__dict__ for s in scored[:per_line]],
            }
        )
    return result
