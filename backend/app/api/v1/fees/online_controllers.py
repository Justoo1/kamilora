"""Fees API, online payments (Kamilora Phase 10), included into the fees
router at /api/v1/fees.

- ``/online/settings``: the gateway keys, who bears the charge, accounts
  (``configure``; seeing them ``read``).
- ``/online/payments``: every online payment (``read``); checking,
  retrying a booking and applying credit (``create``); refunding credit
  (``refund``); deleting failed and abandoned attempts (``delete``).
- ``/online/payouts``: the gateway's payouts against our payments
  (``read``), recording and undoing one (``settle``).
- ``/public/pay/{token}``: the "Pay online" link in bill and reminder
  emails, no sign-in (the signed token is the authority). Rate limited,
  CSRF-exempt by prefix.
"""

from datetime import date, timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi_pagination import Page
from fastapi_pagination.ext.sqlalchemy import paginate as paginate_query
from pydantic import BaseModel
from starlette import status

from api.v1.auth.dependencies import CurrentUser, require_permission
from api.v1.online_payments.models import TxnStatus
from api.v1.online_payments.purposes import all_purposes
from api.v1.online_payments.schemas import (
    BulkDeleteIn,
    BulkDeleteResult,
    CheckKeysOut,
    OnlineSettingsIn,
    OnlineSettingsOut,
    Option,
    PayerStatus,
    PayoutReport,
    ReasonIn,
    RecordSettlementIn,
    Ref,
    SettlementListItem,
    StartOut,
    TxnListItem,
    TxnOut,
)
from api.v1.online_payments.services import confirm as confirm_services
from api.v1.online_payments.services import settings as settings_services
from api.v1.online_payments.services import settlements as settlement_services
from api.v1.online_payments.services import transactions as txn_services
from core.dependencies import CurrentCompany, DbSession
from core.middlewares import limiter
from core.validators import company_today, field_error

from . import online as online_services

APP = "fees"

router = APIRouter()

can_read = Depends(require_permission(APP, ["read"]))
can_create = Depends(require_permission(APP, ["create"]))
can_delete = Depends(require_permission(APP, ["delete"]))
can_configure = Depends(require_permission(APP, ["configure"]))
can_refund = Depends(require_permission(APP, ["refund"]))
can_settle = Depends(require_permission(APP, ["settle"]))

NO_CONTENT = status.HTTP_204_NO_CONTENT


# ── Settings ──────────────────────────────────────────────────────────────────


class OnlineOptions(BaseModel):
    journals: list[Ref]
    charges_accounts: list[Ref]


@router.get(
    "/online/settings", response_model=OnlineSettingsOut, dependencies=[can_read]
)
def get_online_settings(db: DbSession, company_id: CurrentCompany):
    return settings_services.get_settings(db, company_id=company_id)


@router.put(
    "/online/settings", response_model=OnlineSettingsOut, dependencies=[can_configure]
)
def update_online_settings(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    data: OnlineSettingsIn,
):
    return settings_services.update_settings(
        db, data, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.post(
    "/online/settings/check-keys",
    response_model=CheckKeysOut,
    dependencies=[can_configure],
)
def check_online_keys(
    db: DbSession, company_id: CurrentCompany, current_user: CurrentUser
):
    return settings_services.check_keys(
        db, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.post(
    "/online/settings/setup-accounts",
    response_model=OnlineSettingsOut,
    dependencies=[can_configure],
)
def setup_online_accounts(
    db: DbSession, company_id: CurrentCompany, current_user: CurrentUser
):
    return settings_services.setup_accounts(
        db, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.get(
    "/online/options", response_model=OnlineOptions, dependencies=[can_configure]
)
def online_options(db: DbSession, company_id: CurrentCompany):
    return settings_services.options(db, company_id=company_id)


# ── Payments ──────────────────────────────────────────────────────────────────


class OnlineSummary(BaseModel):
    #: Needing attention: taken but not recorded, or credit held.
    attention: int
    purposes: list[Option]
    ready: bool


@router.get(
    "/online/payments/summary", response_model=OnlineSummary, dependencies=[can_read]
)
def online_summary(db: DbSession, company_id: CurrentCompany):
    attention = txn_services.transactions_query(
        db, company_id=company_id, attention=True
    ).count()
    return OnlineSummary(
        attention=attention,
        purposes=[Option(value=p.key, label=p.label) for p in all_purposes()],
        ready=online_services.online_available(db, company_id),
    )


@router.get(
    "/online/payments", response_model=Page[TxnListItem], dependencies=[can_read]
)
def list_online_payments(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(None, max_length=200),
    status_: TxnStatus | None = Query(None, alias="status"),
    purpose: str | None = Query(None, max_length=40),
    attention: bool = False,
    student_id: UUID | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    sort: str | None = Query(None, max_length=40),
):
    if date_from and date_to and date_to < date_from:
        raise field_error("date_to", "To must be on or after From.")
    query = txn_services.transactions_query(
        db,
        company_id=company_id,
        q=q,
        status=status_,
        purpose=purpose,
        attention=attention,
        subject_id=student_id,
        date_from=date_from,
        date_to=date_to,
        sort=sort,
    )
    return paginate_query(
        db, query, transformer=lambda rows: [txn_services.list_item(r) for r in rows]
    )


@router.post(
    "/online/payments/bulk-delete",
    response_model=BulkDeleteResult,
    dependencies=[can_delete],
)
def bulk_delete_online_payments(
    db: DbSession, company_id: CurrentCompany, data: BulkDeleteIn
):
    return txn_services.bulk_delete(db, data.ids, company_id=company_id)


@router.get("/online/payments/{txn_id}", response_model=TxnOut, dependencies=[can_read])
def get_online_payment(txn_id: UUID, db: DbSession, company_id: CurrentCompany):
    return txn_services.txn_out(
        db, txn_services.get_row(db, txn_id, company_id=company_id)
    )


@router.post(
    "/online/payments/{txn_id}/check",
    response_model=TxnOut,
    dependencies=[can_create],
)
def check_online_payment(
    txn_id: UUID, db: DbSession, company_id: CurrentCompany, current_user: CurrentUser
):
    """Ask the gateway how a payment (and any pending refund) stands now."""
    row = txn_services.get_row(db, txn_id, company_id=company_id)
    row = confirm_services.check(db, row, actor_id=current_user.get_uuid())
    return txn_services.txn_out(db, row)


@router.post(
    "/online/payments/{txn_id}/retry",
    response_model=TxnOut,
    dependencies=[can_create],
)
def retry_online_payment(
    txn_id: UUID, db: DbSession, company_id: CurrentCompany, current_user: CurrentUser
):
    """Book a payment that was taken but not recorded."""
    row = txn_services.get_row(db, txn_id, company_id=company_id)
    row = confirm_services.retry(db, row, actor_id=current_user.get_uuid())
    return txn_services.txn_out(db, row)


@router.post(
    "/online/payments/{txn_id}/apply-credit",
    response_model=TxnOut,
    dependencies=[can_create],
)
def apply_online_credit(
    txn_id: UUID,
    data: online_services.ApplyCreditIn,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    return online_services.apply_credit(
        db, txn_id, data, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.post(
    "/online/payments/{txn_id}/refund",
    response_model=TxnOut,
    dependencies=[can_refund],
)
def refund_online_credit(
    txn_id: UUID,
    data: ReasonIn,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    """Refund the credit held on a payment through the gateway."""
    row = txn_services.get_row(db, txn_id, company_id=company_id)
    row = confirm_services.refund_credit(
        db, row, data.reason, actor_id=current_user.get_uuid()
    )
    return txn_services.txn_out(db, row)


@router.delete(
    "/online/payments/{txn_id}", status_code=NO_CONTENT, dependencies=[can_delete]
)
def delete_online_payment(txn_id: UUID, db: DbSession, company_id: CurrentCompany):
    txn_services.delete(db, txn_id, company_id=company_id)
    return Response(status_code=NO_CONTENT)


# ── Payouts ───────────────────────────────────────────────────────────────────


@router.get("/online/payouts", response_model=PayoutReport, dependencies=[can_read])
def payout_report(
    db: DbSession,
    company_id: CurrentCompany,
    date_from: date | None = None,
    date_to: date | None = None,
):
    to = date_to or company_today(db, company_id)
    frm = date_from or (to - timedelta(days=30))
    return settlement_services.payout_report(
        db, company_id=company_id, date_from=frm, date_to=to
    )


@router.get(
    "/online/payouts/journals", response_model=list[Ref], dependencies=[can_settle]
)
def payout_journals(db: DbSession, company_id: CurrentCompany):
    return settlement_services.bank_journals(db, company_id)


@router.get(
    "/online/payouts/recorded",
    response_model=Page[SettlementListItem],
    dependencies=[can_read],
)
def recorded_payouts(db: DbSession, company_id: CurrentCompany):
    from api.v1.online_payments.models import OpaySettlement

    query = (
        db.query(OpaySettlement)
        .filter(OpaySettlement.company_id == company_id)
        .order_by(OpaySettlement.date.desc(), OpaySettlement.created_at.desc())
    )
    return paginate_query(
        db,
        query,
        transformer=lambda rows: [
            settlement_services.settlement_item(db, r) for r in rows
        ],
    )


@router.post(
    "/online/payouts", response_model=SettlementListItem, dependencies=[can_settle]
)
def record_payout(
    data: RecordSettlementIn,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    return settlement_services.record_settlement(
        db, data, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.post(
    "/online/payouts/{settlement_id}/undo",
    response_model=SettlementListItem,
    dependencies=[can_settle],
)
def undo_payout(
    settlement_id: UUID,
    data: ReasonIn,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
):
    return settlement_services.undo_settlement(
        db,
        settlement_id,
        data.reason,
        company_id=company_id,
        actor_id=current_user.get_uuid(),
    )


# ── Pay link (public) ─────────────────────────────────────────────────────────


@router.get("/public/pay/{token}", response_model=online_services.PayLinkInfo)
@limiter.limit("60/minute")
def pay_link_info(request: Request, response: Response, token: str, db: DbSession):
    return online_services.pay_link_info(db, token[:500])


@router.post("/public/pay/{token}", response_model=StartOut)
@limiter.limit("10/minute;50/day")
def pay_link_start(
    request: Request,
    response: Response,
    token: str,
    data: online_services.PayLinkIn,
    db: DbSession,
):
    return online_services.start_from_link(db, token[:500], data)


@router.get("/public/pay/{token}/payments/{reference}", response_model=PayerStatus)
@limiter.limit("60/minute")
def pay_link_payment(
    request: Request, response: Response, token: str, reference: str, db: DbSession
):
    return online_services.link_payment(db, token[:500], reference)
