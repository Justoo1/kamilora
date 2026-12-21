"""Routes for many schools on one server (Phase 15).

- ``/tenants/operator/*``: the operator console (``require_operator``).
- ``/tenants/my``: the school's own subscription (its administrators). The
  guard (``guard.py``) keeps ``/tenants/my*`` open to a read-only or
  switched-off school, so it can always pay and export.
"""

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi_pagination import Page
from fastapi_pagination.ext.sqlalchemy import paginate as paginate_query

from api.v1.auth.dependencies import CurrentUser, require_admin, require_operator
from api.v1.auth.schemas import AccessTokenResponse
from api.v1.online_payments.schemas import PayerStatus, StartOut
from core.dependencies import CurrentCompany, DbSession
from core.middlewares import limiter
from core.report_engine import pdf_response
from core.utils import get_client_ip

from . import billing, services, signup
from .models import AccountState
from .schemas import (
    BulkDeleteResult,
    BulkIds,
    CoverExtend,
    DeleteIn,
    HoldChange,
    InviteBatch,
    InviteResult,
    MyPlanChange,
    MySubscription,
    OpeningOptions,
    PlanChange,
    PlanIn,
    PlanOut,
    ReasonIn,
    SchoolCreate,
    SchoolDetail,
    SchoolListItem,
    SettingsIn,
    SettingsOut,
    SetupDone,
    StateChange,
    SupportSessionOut,
)

router = APIRouter()
operator = [Depends(require_operator)]

NO_CONTENT = status.HTTP_204_NO_CONTENT


# ── Operator: schools ─────────────────────────────────────────────────────────


@router.get(
    "/operator/schools", response_model=Page[SchoolListItem], dependencies=operator
)
def list_schools(
    db: DbSession,
    q: str | None = Query(None, max_length=200),
    state: AccountState | None = None,
    plan_id: UUID | None = None,
    sort: str | None = Query(None),
):
    query = services.schools_query(db, q=q, state=state, plan_id=plan_id, sort=sort)
    return paginate_query(
        db, query, transformer=lambda rows: services.school_rows(db, rows)
    )


@router.get(
    "/operator/schools/{account_id}",
    response_model=SchoolDetail,
    dependencies=operator,
)
def get_school(db: DbSession, account_id: UUID):
    return services.school_detail(db, account_id)


@router.post(
    "/operator/schools/{account_id}/plan",
    response_model=SchoolDetail,
    dependencies=operator,
)
def change_plan(db: DbSession, user: CurrentUser, account_id: UUID, data: PlanChange):
    return services.change_plan(db, account_id, data, actor_id=user.user_id)


@router.post(
    "/operator/schools/{account_id}/state",
    response_model=SchoolDetail,
    dependencies=operator,
)
def change_state(db: DbSession, user: CurrentUser, account_id: UUID, data: StateChange):
    return services.change_state(db, account_id, data, actor_id=user.user_id)


@router.post(
    "/operator/schools/{account_id}/hold",
    response_model=SchoolDetail,
    dependencies=operator,
)
def change_hold(db: DbSession, user: CurrentUser, account_id: UUID, data: HoldChange):
    return services.change_hold(db, account_id, data, actor_id=user.user_id)


@router.post(
    "/operator/schools/{account_id}/cover",
    response_model=SchoolDetail,
    dependencies=operator,
)
def extend_cover(db: DbSession, user: CurrentUser, account_id: UUID, data: CoverExtend):
    return services.extend_cover(db, account_id, data, actor_id=user.user_id)


@router.post(
    "/operator/schools/{account_id}/run",
    response_model=SchoolDetail,
    dependencies=operator,
)
def run_lifecycle(db: DbSession, account_id: UUID):
    """Run the hourly job for this school now."""
    from .lifecycle import run

    run(db, account_ids=[account_id])
    return services.school_detail(db, account_id)


@router.post(
    "/operator/schools/{account_id}/invoice",
    response_model=SchoolDetail,
    dependencies=operator,
)
def issue_invoice(db: DbSession, user: CurrentUser, account_id: UUID):
    """Issue the next period's invoice now."""
    return services.issue_invoice_now(db, account_id, actor_id=user.user_id)


@router.get(
    "/operator/schools/{account_id}/invoices/{invoice_id}/pdf", dependencies=operator
)
def operator_invoice_pdf(db: DbSession, account_id: UUID, invoice_id: UUID):
    pdf, number = services.invoice_pdf_for(db, account_id, invoice_id)
    return pdf_response(pdf, f"invoice-{number}".replace("/", "-"))


# ── Operator: support, export, closing (15e) ──────────────────────────────────


@router.post(
    "/operator/schools/{account_id}/support-session",
    response_model=SupportSessionOut,
    dependencies=operator,
)
def open_support_session(db: DbSession, user: CurrentUser, account_id: UUID):
    """Open the school read-only, while its support access is on. Logged and
    shown to the school."""
    from . import support
    from .accounts import account_or_404

    return support.open_session(
        db, account_or_404(db, account_id), operator_id=user.user_id
    )


@router.post(
    "/operator/schools/{account_id}/exports",
    response_model=SchoolDetail,
    dependencies=operator,
)
def operator_export(db: DbSession, user: CurrentUser, account_id: UUID):
    return services.operator_export(db, account_id, actor_id=user.user_id)


@router.get(
    "/operator/schools/{account_id}/exports/{export_id}/download", dependencies=operator
)
def operator_export_download(db: DbSession, account_id: UUID, export_id: UUID):
    from . import export
    from .accounts import account_or_404

    return export.download(db, account_or_404(db, account_id), export_id)


@router.post(
    "/operator/schools/{account_id}/close",
    response_model=SchoolDetail,
    dependencies=operator,
)
def close_school(db: DbSession, user: CurrentUser, account_id: UUID, data: ReasonIn):
    return services.close_school(db, account_id, data.reason, actor_id=user.user_id)


@router.post(
    "/operator/schools/{account_id}/reopen",
    response_model=SchoolDetail,
    dependencies=operator,
)
def reopen_school(db: DbSession, user: CurrentUser, account_id: UUID, data: ReasonIn):
    return services.reopen_school(db, account_id, data.reason, actor_id=user.user_id)


@router.post(
    "/operator/schools/{account_id}/delete",
    response_model=SchoolDetail,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=operator,
)
def delete_school(db: DbSession, user: CurrentUser, account_id: UUID, data: DeleteIn):
    """Delete a closed school's data for good, once its ``delete_after`` has
    come. Runs on the worker; the history says when it is done."""
    return services.delete_school(db, account_id, data.name, actor_id=user.user_id)


@router.get(
    "/operator/opening-options", response_model=OpeningOptions, dependencies=operator
)
def opening_options(db: DbSession):
    return services.opening_options(db)


@router.post(
    "/operator/schools",
    response_model=SchoolDetail,
    status_code=status.HTTP_201_CREATED,
    dependencies=operator,
)
def create_school(db: DbSession, user: CurrentUser, data: SchoolCreate):
    return services.create_school(db, data, actor_id=user.user_id)


# ── Operator: plans ───────────────────────────────────────────────────────────


@router.get("/operator/plans", response_model=Page[PlanOut], dependencies=operator)
def list_plans(
    db: DbSession,
    q: str | None = Query(None, max_length=200),
    active: bool | None = None,
    sort: str | None = Query(None),
):
    query = services.plans_query(db, q=q, active=active, sort=sort)
    return paginate_query(
        db, query, transformer=lambda rows: services.plan_rows(db, rows)
    )


@router.post(
    "/operator/plans",
    response_model=PlanOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=operator,
)
def create_plan(db: DbSession, data: PlanIn):
    return services.create_plan(db, data)


@router.post(
    "/operator/plans/bulk-delete",
    response_model=BulkDeleteResult,
    dependencies=operator,
)
def bulk_delete_plans(db: DbSession, data: BulkIds):
    return services.bulk_delete_plans(db, data.ids)


@router.get("/operator/plans/{plan_id}", response_model=PlanOut, dependencies=operator)
def get_plan(db: DbSession, plan_id: UUID):
    return services.get_plan(db, plan_id)


@router.put("/operator/plans/{plan_id}", response_model=PlanOut, dependencies=operator)
def update_plan(db: DbSession, plan_id: UUID, data: PlanIn):
    return services.update_plan(db, plan_id, data)


@router.delete(
    "/operator/plans/{plan_id}", status_code=NO_CONTENT, dependencies=operator
)
def delete_plan(db: DbSession, plan_id: UUID):
    services.delete_plan(db, plan_id)
    return Response(status_code=NO_CONTENT)


# ── Operator: settings ────────────────────────────────────────────────────────


@router.get("/operator/settings", response_model=SettingsOut, dependencies=operator)
def get_settings(db: DbSession):
    return services.settings_out(db)


@router.put("/operator/settings", response_model=SettingsOut, dependencies=operator)
def update_settings(db: DbSession, data: SettingsIn):
    return services.update_settings(db, data)


# ── The school's own subscription ─────────────────────────────────────────────


@router.get("/my", response_model=MySubscription, dependencies=[Depends(require_admin)])
def my_subscription(db: DbSession, company_id: CurrentCompany):
    return services.my_subscription(db, company_id)


@router.put(
    "/my/plan", response_model=MySubscription, dependencies=[Depends(require_admin)]
)
def my_change_plan(
    db: DbSession, user: CurrentUser, company_id: CurrentCompany, data: MyPlanChange
):
    return services.my_change_plan(db, company_id, data, actor_id=user.user_id)


@router.get("/my/invoices/{invoice_id}/pdf", dependencies=[Depends(require_admin)])
def my_invoice_pdf(db: DbSession, company_id: CurrentCompany, invoice_id: UUID):
    account = services.accounts.account_for(db, company_id)
    pdf, number = services.invoice_pdf_for(db, account.id, invoice_id)
    return pdf_response(pdf, f"invoice-{number}".replace("/", "-"))


@router.post(
    "/my/invoices/{invoice_id}/pay",
    response_model=StartOut,
    dependencies=[Depends(require_admin)],
)
def my_pay_invoice(
    db: DbSession, user: CurrentUser, company_id: CurrentCompany, invoice_id: UUID
):
    """The gateway's payment page for the invoice's balance."""
    from api.v1.users.models import User

    account = services.accounts.account_for(db, company_id)
    person = db.get(User, user.user_id)
    return billing.start_payment(db, account, invoice_id, user=person)


@router.get(
    "/my/payments/{reference}",
    response_model=PayerStatus,
    dependencies=[Depends(require_admin)],
)
def my_payment(db: DbSession, company_id: CurrentCompany, reference: str):
    account = services.accounts.account_for(db, company_id)
    return billing.payment_status(db, account, reference)


@router.post(
    "/my/support", response_model=MySubscription, dependencies=[Depends(require_admin)]
)
def my_support_on(db: DbSession, user: CurrentUser, company_id: CurrentCompany):
    """Let the people who run the server look at the school, read-only, for
    the next 24 hours."""
    return services.my_support(db, company_id, on=True, actor_id=user.user_id)


@router.delete(
    "/my/support", response_model=MySubscription, dependencies=[Depends(require_admin)]
)
def my_support_off(db: DbSession, user: CurrentUser, company_id: CurrentCompany):
    return services.my_support(db, company_id, on=False, actor_id=user.user_id)


@router.post(
    "/my/exports", response_model=MySubscription, dependencies=[Depends(require_admin)]
)
def my_export(db: DbSession, user: CurrentUser, company_id: CurrentCompany):
    """A zip of everything the school holds: a CSV file per table and its
    stored files. Made in the background; listed when ready."""
    return services.my_export(db, company_id, actor_id=user.user_id)


@router.get("/my/exports/{export_id}/download", dependencies=[Depends(require_admin)])
def my_export_download(db: DbSession, company_id: CurrentCompany, export_id: UUID):
    from . import export

    account = services.accounts.account_for(db, company_id)
    return export.download(db, account, export_id)


@router.post(
    "/my/setup/invite",
    response_model=list[InviteResult],
    dependencies=[Depends(require_admin)],
)
def setup_invite(
    db: DbSession, user: CurrentUser, company_id: CurrentCompany, data: InviteBatch
):
    """The set-up wizard's staff step: one result per person, so one address
    already in use doesn't stop the rest."""
    from fastapi import HTTPException

    from .opening import invite

    results: list[InviteResult] = []
    for person in data.people:
        try:
            invite(
                db,
                company_id,
                email=person.email.strip().lower(),
                full_name=person.full_name,
                role=person.role,
                actor_id=user.user_id,
            )
            results.append(InviteResult(email=person.email, ok=True))
        except HTTPException as exc:
            db.rollback()
            detail = exc.detail
            message = detail.get("message") if isinstance(detail, dict) else str(detail)
            results.append(InviteResult(email=person.email, ok=False, message=message))
    return results


@router.post(
    "/my/setup/done", status_code=NO_CONTENT, dependencies=[Depends(require_admin)]
)
def setup_done(
    db: DbSession, user: CurrentUser, company_id: CurrentCompany, data: SetupDone
):
    from .opening import finish_setup

    finish_setup(db, company_id, actor_id=user.user_id, skipped=data.skipped)
    return Response(status_code=NO_CONTENT)


# ── Public: Start your school ─────────────────────────────────────────────────
# Rate-limited routes take ``response``: the limiter writes its headers there
# (tests/core/test_public_rate_limits.py).


@router.get("/public/signup", response_model=signup.SignupInfo)
@limiter.limit("60/minute")
def signup_info(request: Request, response: Response, db: DbSession):
    return signup.signup_info(db)


@router.post("/public/signup", response_model=signup.SignupStarted)
@limiter.limit("5/minute;30/day")
def signup_start(
    request: Request, response: Response, db: DbSession, data: signup.SignupIn
):
    return signup.start(db, data, ip=get_client_ip(request))


@router.post("/public/signup/resend", response_model=signup.SignupStarted)
@limiter.limit("3/minute;20/day")
def signup_resend(
    request: Request, response: Response, db: DbSession, data: signup.SignupResendIn
):
    return signup.resend(db, data.signup_id)


@router.post("/public/signup/verify", response_model=AccessTokenResponse)
@limiter.limit("10/minute")
def signup_verify(
    request: Request, response: Response, db: DbSession, data: signup.SignupVerifyIn
):
    """The emailed code: the school opens and its administrator is signed in.
    Typing the code proved the address, so no sign-in code is asked."""
    from api.v1.auth import service as auth_service
    from api.v1.auth.controllers import (
        _get_device_id,
        _set_csrf_cookie,
        _set_refresh_cookie,
        _to_access_response,
    )

    user = signup.verify(db, data)
    token = auth_service.issue_session(
        user,
        db,
        get_client_ip(request),
        request.headers.get("user-agent"),
        _get_device_id(request),
        login_detail={"method": "school_signup"},
    )
    _set_refresh_cookie(response, token.refresh_token)
    csrf_token = _set_csrf_cookie(response)
    return _to_access_response(token, csrf_token)
