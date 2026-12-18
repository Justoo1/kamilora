"""Online payments API, mounted at /api/v1/online_payments.

Public only: the staff screens are the Fees app's routes, and a payer
starts a payment from the app it is for (the portal, a pay link, the
admissions status page).

- ``POST /public/paystack/webhook``: Paystack's events. The transaction is
  found by its reference, then the body's signature is checked with that
  school's secret key; an event about a reference we don't know is
  acknowledged and ignored (so Paystack stops retrying it).
- ``/public/sandbox/{reference}``: the development sandbox's "hosted page"
  (``ONLINE_PAYMENTS_SANDBOX``); 404 everywhere else.

Both are CSRF-exempt by prefix (``core/middlewares.py``): neither carries a
browser session.
"""

import json

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel
from starlette import status

from core.config import config
from core.dependencies import DbSession
from core.loggers import logger
from core.middlewares import limiter

from .gateways import GatewayError
from .gateways.sandbox import DECLINED, PAID
from .models import Provider, TxnStatus
from .services import transactions as txn_services
from .services.common import find_settings, gateway_for
from .services.confirm import confirm, handle_event

router = APIRouter(tags=["Online payments"])


@router.post("/public/paystack/webhook")
async def paystack_webhook(request: Request, db: DbSession):
    body = await request.body()
    try:
        payload = json.loads(body or b"{}")
    except ValueError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Not JSON.") from None
    event = str(payload.get("event") or "")
    data = payload.get("data") or {}
    reference = data.get("reference")
    if event.startswith("refund."):
        transaction = data.get("transaction")
        reference = data.get("transaction_reference") or (
            transaction.get("reference") if isinstance(transaction, dict) else None
        )
    if not reference or not isinstance(reference, str):
        return {"ok": True}
    txn = txn_services.by_reference(db, reference[:40])
    if txn is None or txn.provider != Provider.paystack:
        return {"ok": True}
    settings = find_settings(db, txn.company_id)
    try:
        gateway = gateway_for(db, settings) if settings else None
    except GatewayError:
        gateway = None
    if gateway is None or not gateway.signature_ok(
        body, request.headers.get("x-paystack-signature")
    ):
        logger.warning("Paystack webhook with a bad signature for %s", reference)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Bad signature.")
    handle_event(db, txn, event)
    return {"ok": True}


# ── Development sandbox ───────────────────────────────────────────────────────


class SandboxPage(BaseModel):
    reference: str
    school: str
    description: str
    amount: float
    charge: float
    total: float
    currency: str
    status: str
    return_url: str | None


class SandboxAction(BaseModel):
    action: str


class SandboxDone(BaseModel):
    redirect_url: str | None
    status: str


def _sandbox_txn(db, reference: str):
    if not config.ONLINE_PAYMENTS_SANDBOX:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found.")
    txn = txn_services.by_reference(db, reference[:40])
    if txn is None or txn.provider != Provider.sandbox:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Payment not found.")
    return txn


@router.get("/public/sandbox/{reference}", response_model=SandboxPage)
@limiter.limit("60/minute")
def sandbox_page(request: Request, response: Response, reference: str, db: DbSession):
    from api.v1.company.models import Company

    txn = _sandbox_txn(db, reference)
    company = db.get(Company, txn.company_id)
    return SandboxPage(
        reference=txn.reference,
        school=(company.company_name if company else None) or "",
        description=txn.description,
        amount=float(txn.amount),
        charge=float(txn.charge),
        total=float(txn.total),
        currency=txn.currency,
        status=txn.status.value,
        return_url=txn.return_url,
    )


@router.post("/public/sandbox/{reference}", response_model=SandboxDone)
@limiter.limit("30/minute")
def sandbox_act(
    request: Request,
    response: Response,
    reference: str,
    data: SandboxAction,
    db: DbSession,
):
    txn = _sandbox_txn(db, reference)
    if data.action not in ("pay", "decline"):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Pay or decline.")
    if txn.status != TxnStatus.pending:
        return SandboxDone(redirect_url=txn.return_url, status=txn.status.value)
    txn.context = {
        **(txn.context or {}),
        "sandbox": PAID if data.action == "pay" else DECLINED,
    }
    db.commit()
    # As a gateway's webhook would: the payer's return page confirms too.
    txn = confirm(db, txn)
    return SandboxDone(redirect_url=txn.return_url, status=txn.status.value)
