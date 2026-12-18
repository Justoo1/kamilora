"""The online payment settings: keys, who bears the charge, accounts."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.orm import Session

from api.v1.accounting.models import (
    Account,
    AccountType,
    CashFlowSection,
    Journal,
    JournalType,
)
from core.config import config
from core.db import safe_commit, safe_flush
from core.security import encrypt_secret
from core.validators import field_error

from ..gateways import GatewayError
from ..models import PROVIDER_LABELS, OpaySettings, Provider
from ..schemas import CheckKeysOut, OnlineSettingsIn, OnlineSettingsOut, Option, Ref
from .common import (
    currency,
    gateway_for,
    get_settings_row,
    post_note,
    provider_allowed,
    setup_problems,
    test_mode,
    unavailable,
)

RES_MODEL = OpaySettings.__chatter_model__

#: "Set up online payment accounts" adds these when the chart has none.
CLEARING_ACCOUNT = ("1180", "Online payments clearing", AccountType.asset)
CHARGES_ACCOUNT = ("6180", "Payment gateway charges", AccountType.expense)
ONLINE_JOURNAL = ("Online payments", "OPAY")


def webhook_url() -> str:
    return (
        f"{config.FRONTEND_URL.rstrip('/')}/api/online_payments/public/paystack/webhook"
    )


def _ref(obj, name: str) -> Ref | None:
    return Ref(id=obj.id, name=name) if obj is not None else None


def _account_name(account: Account | None) -> str:
    return f"{account.code} {account.name}" if account is not None else ""


def providers() -> list[Option]:
    out = [Option(value=Provider.paystack.value, label=PROVIDER_LABELS["paystack"])]
    if config.ONLINE_PAYMENTS_SANDBOX:
        out.append(
            Option(value=Provider.sandbox.value, label=PROVIDER_LABELS["sandbox"])
        )
    return out


def settings_out(db: Session, row: OpaySettings) -> OnlineSettingsOut:
    problems = setup_problems(db, row)
    clearing = (
        db.get(Account, row.journal.default_debit_account_id)
        if row.journal is not None and row.journal.default_debit_account_id
        else None
    )
    return OnlineSettingsOut(
        id=row.id,
        enabled=row.enabled,
        provider=row.provider,
        providers=providers(),
        public_key=row.public_key,
        secret_key_set=bool(row.secret_key_enc),
        secret_key_hint=row.secret_key_hint,
        test_mode=test_mode(db, row),
        keys_checked_at=row.keys_checked_at,
        payer_bears_charge=row.payer_bears_charge,
        charge_percent=float(row.charge_percent or 0),
        minimum_amount=float(row.minimum_amount or 0),
        pay_links_in_emails=row.pay_links_in_emails,
        journal=_ref(row.journal, row.journal.name if row.journal else ""),
        charges_account=_ref(row.charges_account, _account_name(row.charges_account)),
        clearing_account=_ref(clearing, _account_name(clearing)),
        webhook_url=webhook_url(),
        currency=currency(db, row.company_id),
        problems=problems,
        ready=row.enabled and not problems,
    )


def get_settings(db: Session, *, company_id: UUID) -> OnlineSettingsOut:
    row = get_settings_row(db, company_id)
    out = settings_out(db, row)
    safe_commit(db)
    return out


def _journal(db: Session, journal_id: UUID | None, company_id: UUID) -> Journal | None:
    if journal_id is None:
        return None
    journal = (
        db.query(Journal)
        .filter(Journal.id == journal_id, Journal.company_id == company_id)
        .first()
    )
    if journal is None:
        raise field_error("journal_id", "Journal not found.")
    if journal.type != JournalType.bank:
        raise field_error(
            "journal_id",
            "Pick a bank-type journal: money held at the gateway is like money in "
            "a bank account.",
        )
    if journal.default_debit_account_id is None:
        raise field_error(
            "journal_id",
            f"The {journal.name} journal has no default debit account (the "
            "clearing account). Set it in Accounting, or use Set up online "
            "payment accounts.",
        )
    return journal


def _charges_account(db: Session, account_id: UUID | None, company_id: UUID):
    if account_id is None:
        return None
    account = (
        db.query(Account)
        .filter(Account.id == account_id, Account.company_id == company_id)
        .first()
    )
    if account is None:
        raise field_error("charges_account_id", "Account not found.")
    if account.type != AccountType.expense:
        raise field_error("charges_account_id", "Pick an expense account.")
    return account


def update_settings(
    db: Session, data: OnlineSettingsIn, *, company_id: UUID, actor_id: UUID | None
) -> OnlineSettingsOut:
    row = get_settings_row(db, company_id)
    if not provider_allowed(data.provider):
        raise field_error("provider", "The sandbox is only available in development.")
    if data.provider == Provider.paystack:
        if data.secret_key and not data.secret_key.startswith(("sk_test_", "sk_live_")):
            raise field_error(
                "secret_key",
                "A Paystack secret key starts with sk_test_ or sk_live_.",
            )
        if data.public_key and not data.public_key.startswith(("pk_test_", "pk_live_")):
            raise field_error(
                "public_key",
                "A Paystack public key starts with pk_test_ or pk_live_.",
            )
        secret_mode = data.secret_key.split("_")[1] if data.secret_key else None
        public_mode = data.public_key.split("_")[1] if data.public_key else None
        if secret_mode and public_mode and secret_mode != public_mode:
            raise field_error(
                "public_key",
                "The public key and the secret key must both be test keys or "
                "both be live keys.",
            )
    journal = _journal(db, data.journal_id, company_id)
    _charges_account(db, data.charges_account_id, company_id)

    notes: list[str] = []
    if data.clear_secret_key and row.secret_key_enc:
        row.secret_key_enc = None
        row.secret_key_hint = None
        row.keys_checked_at = None
        notes.append("Secret key removed.")
    elif data.secret_key:
        row.secret_key_enc = encrypt_secret(data.secret_key)
        hint = data.secret_key[-4:]
        if hint != row.secret_key_hint:
            notes.append(f"Secret key changed (now ends in {hint}).")
        else:
            notes.append("Secret key entered again.")
        row.secret_key_hint = hint
        row.keys_checked_at = None
    if (data.public_key or None) != (row.public_key or None):
        notes.append("Public key changed.")
    if data.journal_id != row.journal_id:
        notes.append(f"Online payments journal: {journal.name if journal else '—'}.")
    if data.charges_account_id != row.charges_account_id:
        account = (
            db.get(Account, data.charges_account_id)
            if data.charges_account_id
            else None
        )
        notes.append(f"Gateway charges account: {_account_name(account) or '—'}.")

    row.provider = data.provider
    row.public_key = data.public_key
    row.payer_bears_charge = data.payer_bears_charge
    row.charge_percent = data.charge_percent
    row.minimum_amount = data.minimum_amount
    row.pay_links_in_emails = data.pay_links_in_emails
    row.journal_id = data.journal_id
    row.charges_account_id = data.charges_account_id
    safe_flush(db)
    db.refresh(row)
    if data.enabled and not row.enabled:
        problems = setup_problems(db, row)
        if problems:
            raise field_error("enabled", "Can't switch on yet: " + " ".join(problems))
    row.enabled = data.enabled
    safe_commit(db)
    if notes:
        post_note(
            db,
            res_model=RES_MODEL,
            res_id=row.id,
            company_id=company_id,
            actor_id=actor_id,
            body=" ".join(notes),
        )
    db.refresh(row)
    return settings_out(db, row)


def check_keys(db: Session, *, company_id: UUID, actor_id: UUID | None) -> CheckKeysOut:
    row = get_settings_row(db, company_id)
    try:
        gateway = gateway_for(db, row)
        gateway.check_keys()
    except GatewayError as exc:
        safe_commit(db)
        return CheckKeysOut(ok=False, message=str(exc), test_mode=False)
    row.keys_checked_at = datetime.now(UTC)
    safe_commit(db)
    mode = "test keys: no real money is taken" if gateway.test_mode else "live keys"
    post_note(
        db,
        res_model=RES_MODEL,
        res_id=row.id,
        company_id=company_id,
        actor_id=actor_id,
        body=f"Keys checked with {gateway.label}: they work ({mode}).",
    )
    return CheckKeysOut(
        ok=True,
        message=f"{gateway.label} accepted the keys ({mode}).",
        test_mode=gateway.test_mode,
    )


def setup_accounts(
    db: Session, *, company_id: UUID, actor_id: UUID | None
) -> OnlineSettingsOut:
    """Fill the journal and the charges account if empty: an account with
    the default code is used if the chart has one, else it is added; the
    Online payments journal (OPAY) likewise."""
    row = get_settings_row(db, company_id)
    added: list[str] = []
    filled: list[str] = []

    def account_for(code: str, name: str, kind: AccountType) -> Account:
        account = (
            db.query(Account)
            .filter(Account.company_id == company_id, Account.code == code)
            .first()
        )
        if account is None:
            account = Account(
                company_id=company_id,
                code=code,
                name=name,
                type=kind,
                is_reconcilable=kind == AccountType.asset,
                cash_flow_section=CashFlowSection.operating,
            )
            db.add(account)
            db.flush()
            added.append(f"{code} {name}")
        return account

    if row.charges_account_id is None:
        account = account_for(*CHARGES_ACCOUNT)
        row.charges_account_id = account.id
        filled.append(f"Gateway charges account: {_account_name(account)}")
    if row.journal is None or row.journal.default_debit_account_id is None:
        name, code = ONLINE_JOURNAL
        journal = (
            db.query(Journal)
            .filter(Journal.company_id == company_id, Journal.code == code)
            .first()
        )
        if journal is None:
            clearing = account_for(*CLEARING_ACCOUNT)
            journal = Journal(
                company_id=company_id,
                name=name,
                code=code,
                type=JournalType.bank,
                default_debit_account_id=clearing.id,
                default_credit_account_id=clearing.id,
            )
            db.add(journal)
            db.flush()
            added.append(f"journal {name} ({code})")
        elif journal.default_debit_account_id is None:
            clearing = account_for(*CLEARING_ACCOUNT)
            journal.default_debit_account_id = clearing.id
            journal.default_credit_account_id = (
                journal.default_credit_account_id or clearing.id
            )
        row.journal_id = journal.id
        filled.append(f"Online payments journal: {journal.name}")
    if filled:
        safe_flush(db)
        body = "Online payment accounts set up:\n" + "\n".join(filled)
        if added:
            body += "\nAdded to the chart of accounts: " + ", ".join(added) + "."
        post_note(
            db,
            res_model=RES_MODEL,
            res_id=row.id,
            company_id=company_id,
            actor_id=actor_id,
            body=body,
        )
    db.expire_all()
    return get_settings(db, company_id=company_id)


def options(db: Session, *, company_id: UUID) -> dict:
    journals = (
        db.query(Journal)
        .filter(Journal.company_id == company_id, Journal.type == JournalType.bank)
        .order_by(Journal.name)
        .all()
    )
    accounts = (
        db.query(Account)
        .filter(
            Account.company_id == company_id,
            Account.type == AccountType.expense,
            Account.is_active.is_(True),
        )
        .order_by(Account.code)
        .all()
    )
    return {
        "journals": [Ref(id=j.id, name=j.name) for j in journals],
        "charges_accounts": [Ref(id=a.id, name=_account_name(a)) for a in accounts],
    }


__all__ = [
    "check_keys",
    "get_settings",
    "options",
    "settings_out",
    "setup_accounts",
    "unavailable",
    "update_settings",
    "webhook_url",
]
