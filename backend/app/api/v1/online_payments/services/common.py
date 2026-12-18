"""Helpers every online-payments service uses: the settings row, the
company's gateway, money and the charge a payer pays, audit notes."""

from __future__ import annotations

import secrets
from decimal import ROUND_CEILING, ROUND_HALF_UP, Decimal
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from api.v1.chatter.models import MessageType
from api.v1.chatter.schemas import MessageCreate
from api.v1.chatter.services import post_message
from api.v1.company.models import Company
from core.config import config
from core.security import decrypt_secret

from ..gateways import Gateway, GatewayError
from ..models import OpaySettings, Provider

TWO_DP = Decimal("0.01")
ZERO = Decimal("0")


def q2(value) -> Decimal:
    if value is None:
        return ZERO.quantize(TWO_DP)
    return Decimal(str(value)).quantize(TWO_DP, rounding=ROUND_HALF_UP)


def fmt_money(value, currency: str = "") -> str:
    return f"{currency} {q2(value):,.2f}".strip()


def currency(db: Session, company_id: UUID) -> str:
    company = db.get(Company, company_id)
    return ((company.default_currency if company else None) or "USD").upper()


def conflict(message: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_409_CONFLICT, detail=message)


def unavailable(message: str) -> HTTPException:
    """The gateway didn't answer or refused: the request may work later."""
    return HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=message)


def post_note(
    db: Session,
    *,
    res_model: str,
    res_id: UUID,
    company_id: UUID,
    actor_id: UUID | None,
    body: str,
) -> None:
    """A system entry on a record's thread (undeletable). Commits."""
    post_message(
        db,
        res_model=res_model,
        res_id=res_id,
        company_id=company_id,
        author_id=actor_id,
        data=MessageCreate(body=body, is_internal=True, message_type=MessageType.note),
        auto_follow=False,
        is_system=True,
    )


def new_reference() -> str:
    """``OP`` and 20 hex digits: unique for the gateway, unguessable."""
    return "OP" + secrets.token_hex(10).upper()


# ── Settings and the gateway ──────────────────────────────────────────────────


def get_settings_row(db: Session, company_id: UUID) -> OpaySettings:
    row = db.query(OpaySettings).filter(OpaySettings.company_id == company_id).first()
    if row is None:
        row = OpaySettings(company_id=company_id)
        db.add(row)
        db.flush()
    return row


def find_settings(db: Session, company_id: UUID) -> OpaySettings | None:
    return db.query(OpaySettings).filter(OpaySettings.company_id == company_id).first()


def provider_allowed(provider: Provider) -> bool:
    return provider != Provider.sandbox or config.ONLINE_PAYMENTS_SANDBOX


def gateway_for(db: Session, row: OpaySettings) -> Gateway:
    """The company's gateway, or ``GatewayError`` saying what is missing."""
    if row.provider == Provider.sandbox:
        if not config.ONLINE_PAYMENTS_SANDBOX:
            raise GatewayError(
                "The sandbox provider is only available in development. Pick "
                "Paystack in Fees → Configuration → Online payments."
            )
        from ..gateways.sandbox import SandboxGateway

        return SandboxGateway(db, row.company_id)
    if not row.secret_key_enc:
        raise GatewayError("No Paystack secret key is set.")
    from ..gateways.paystack import PaystackGateway

    return PaystackGateway(decrypt_secret(row.secret_key_enc))


def clearing_account_id(row: OpaySettings) -> UUID | None:
    journal = row.journal
    return journal.default_debit_account_id if journal is not None else None


def setup_problems(db: Session, row: OpaySettings) -> list[str]:
    """What stops payments being taken, in words; empty = ready."""
    out: list[str] = []
    if not provider_allowed(row.provider):
        out.append("The sandbox provider is only available in development.")
    if row.provider == Provider.paystack and not row.secret_key_enc:
        out.append("Enter the Paystack secret key.")
    if row.journal is None:
        out.append("Choose the Online payments journal.")
    elif row.journal.default_debit_account_id is None:
        out.append(
            f"The {row.journal.name} journal has no default debit account (the "
            "clearing account). Set it in Accounting."
        )
    if row.charges_account_id is None:
        out.append("Choose the gateway charges account.")
    try:
        gateway = gateway_for(db, row)
    except GatewayError:
        gateway = None
    cur = currency(db, row.company_id)
    if gateway is not None and cur not in gateway.currencies:
        out.append(
            f"{gateway.label} doesn't take {cur}, the company's currency "
            f"(it takes {', '.join(sorted(gateway.currencies))})."
        )
    return out


def is_ready(db: Session, company_id: UUID) -> bool:
    row = find_settings(db, company_id)
    return bool(row and row.enabled and not setup_problems(db, row))


def test_mode(db: Session, row: OpaySettings) -> bool:
    try:
        return gateway_for(db, row).test_mode
    except GatewayError:
        return False


# ── The payer's charge ────────────────────────────────────────────────────────


def charge_for(row: OpaySettings, amount: Decimal) -> Decimal:
    """What the payer pays on top so the school nets ``amount`` after the
    gateway keeps its rate of the total: ``amount / (1 − rate)`` rounded up
    to the cent, less ``amount``. Nothing when the school bears it."""
    if not row.payer_bears_charge:
        return ZERO.quantize(TWO_DP)
    rate = Decimal(row.charge_percent or 0) / 100
    if rate <= 0:
        return ZERO.quantize(TWO_DP)
    total = (Decimal(amount) / (1 - rate)).quantize(TWO_DP, rounding=ROUND_CEILING)
    return q2(total - q2(amount))
