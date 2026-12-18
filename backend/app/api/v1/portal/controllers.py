"""Portal API, mounted at /api/v1/portal.

Three parts:

``/public``         accepting an invitation: no sign-in, authorised by the
                    emailed token, rate limited (CSRF-exempt by prefix).
``/me``, ``/my``    the family pages: any signed-in user, scoped to their own
                    children by ``scope.py`` (a staff sign-in that is also a
                    parent gets the same pages for their children).
everything else     the office's, behind the ``portal`` permissions.

Static paths are declared before the ``/{id}`` routes that share a prefix.
"""

import asyncio
import re
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi_pagination import Page
from fastapi_pagination.ext.sqlalchemy import paginate as paginate_query
from starlette import status

from api.v1.auth import service as auth_service
from api.v1.auth.controllers import (
    _get_device_id,
    _set_csrf_cookie,
    _set_refresh_cookie,
    _to_access_response,
)
from api.v1.auth.dependencies import (
    CurrentUser,
    check_permission_now,
    require_permission,
)
from api.v1.auth.schemas import AccessTokenResponse
from api.v1.exams.schemas import FamilyExamTimetable
from api.v1.fees import online as fee_online
from api.v1.online_payments.schemas import PayerStatus, StartOut
from api.v1.school.services import photos as photo_services
from api.v1.users.models import PortalKind, User
from core.dependencies import CurrentCompany, DbSession
from core.middlewares import limiter
from core.report_engine import pdf_response, render_pdf
from core.utils import get_client_ip

from .models import AnnouncementStatus
from .schemas import (
    AccessEntry,
    AccountListItem,
    AnnouncementIn,
    AnnouncementListItem,
    AnnouncementOut,
    AnnouncementUpdate,
    BulkIds,
    BulkInviteIn,
    BulkInviteResult,
    BulkResult,
    ChildAttendance,
    ChildFees,
    ChildOverview,
    ChildTimetable,
    FamilyAnnouncement,
    InviteIn,
    InviteResult,
    PortalMe,
    ReportBrief,
    StudentAccess,
    TermDates,
    WelcomeAcceptIn,
    WelcomeCheckIn,
    WelcomeInfo,
    WithdrawIn,
)
from .scope import fees_or_404, my_students, student_or_404
from .services import accounts as account_services
from .services import announcements as announcement_services
from .services import (
    exam_notice,  # noqa: F401  (registers the announcer)
    family,
)

APP = "portal"

router = APIRouter()

can_read = Depends(require_permission(APP, ["read"]))
can_create = Depends(require_permission(APP, ["create"]))
can_update = Depends(require_permission(APP, ["update"]))
can_delete = Depends(require_permission(APP, ["delete"]))
can_manage = Depends(require_permission(APP, ["manage"]))
can_publish = Depends(require_permission(APP, ["publish"]))


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _me(db, current_user) -> User:
    user = db.get(User, current_user.get_uuid())
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not signed in.")
    return user


def _queue_email(announcement_id: UUID, company_id: UUID) -> None:
    from tasks.portal import email_announcement

    email_announcement.delay(str(announcement_id), str(company_id))


# ══ Public: accepting an invitation ══════════════════════════════════════════
#
# Rate-limited routes take ``response``: the limiter writes its headers there
# (tests/core/test_public_rate_limits.py).


@router.post("/public/welcome/check", response_model=WelcomeInfo)
@limiter.limit("20/minute")
def welcome_check(
    request: Request, response: Response, db: DbSession, data: WelcomeCheckIn
):
    return account_services.welcome_info(db, data.token)


@router.post("/public/welcome", response_model=AccessTokenResponse)
@limiter.limit("10/minute")
def welcome_accept(
    request: Request, response: Response, db: DbSession, data: WelcomeAcceptIn
):
    """Choose a password and sign in. Opening the emailed link proved the
    address, so no sign-in code is asked for this first time."""
    ip = get_client_ip(request)
    agent = request.headers.get("user-agent")
    user = account_services.accept(
        db, data.token, data.password, ip_address=ip, user_agent=agent
    )
    token = auth_service.issue_session(
        user,
        db,
        ip,
        agent,
        _get_device_id(request),
        login_detail={"method": "portal_invitation"},
    )
    _set_refresh_cookie(response, token.refresh_token)
    csrf_token = _set_csrf_cookie(response)
    return _to_access_response(token, csrf_token)


# ══ Families ══════════════════════════════════════════════════════════════════


@router.get("/me", response_model=PortalMe)
def portal_me(db: DbSession, current_user: CurrentUser):
    return family.me(db, _me(db, current_user))


@router.get("/my/term-dates", response_model=TermDates)
def my_term_dates(db: DbSession, current_user: CurrentUser):
    return family.term_dates(db, _me(db, current_user))


@router.get("/my/announcements", response_model=Page[FamilyAnnouncement])
def my_announcements(db: DbSession, current_user: CurrentUser):
    user = _me(db, current_user)
    query = family.announcements_query(db, user)
    if query is None:
        query = announcement_services.family_query(db, user, [], user.company_id)
    if query is None:
        from fastapi_pagination import paginate

        return paginate([])
    return paginate_query(
        db,
        query,
        transformer=lambda rows: [announcement_services.family_out(r) for r in rows],
    )


@router.get("/my/announcements/{announcement_id}", response_model=FamilyAnnouncement)
def my_announcement(db: DbSession, current_user: CurrentUser, announcement_id: UUID):
    user = _me(db, current_user)
    query = family.announcements_query(db, user)
    row = query.filter_by(id=announcement_id).first() if query is not None else None
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Announcement not found.")
    return announcement_services.family_out(row)


@router.get("/my/students/{student_id}/overview", response_model=ChildOverview)
def child_overview(db: DbSession, current_user: CurrentUser, student_id: UUID):
    user = _me(db, current_user)
    return family.overview(db, user, student_or_404(db, user, student_id))


@router.get("/my/students/{student_id}/photo")
def child_photo(
    db: DbSession,
    current_user: CurrentUser,
    student_id: UUID,
    size: Literal["thumb", "full"] = "thumb",
):
    """The child's School photo, for the family's own children only."""
    user = _me(db, current_user)
    mine = student_or_404(db, user, student_id)
    return photo_services.photo_response(
        db, mine.student.id, size, company_id=mine.student.company_id
    )


@router.get("/my/students/{student_id}/attendance", response_model=ChildAttendance)
def child_attendance(db: DbSession, current_user: CurrentUser, student_id: UUID):
    user = _me(db, current_user)
    return family.child_attendance(db, user, student_or_404(db, user, student_id))


@router.get("/my/students/{student_id}/reports", response_model=list[ReportBrief])
def child_reports(db: DbSession, current_user: CurrentUser, student_id: UUID):
    user = _me(db, current_user)
    return family.child_reports(db, user, student_or_404(db, user, student_id))


# No ".pdf" on the path: download managers take over any URL ending in .pdf
# and the page's Print button fails (core/report_engine.pdf_response).
@router.get("/my/students/{student_id}/reports/{report_id}/pdf")
async def child_report_pdf(
    db: DbSession,
    current_user: CurrentUser,
    student_id: UUID,
    report_id: UUID,
    inline: bool = Query(default=True),
):
    def _ctx():
        user = _me(db, current_user)
        mine = student_or_404(db, user, student_id)
        return family.report_card_ctx(db, user, mine, report_id)

    ctx = await asyncio.to_thread(_ctx)
    pdf = await asyncio.to_thread(render_pdf, "exams/report_card.html", ctx)
    return pdf_response(pdf, f"{_slug(ctx['filename'])}.pdf", inline=inline)


@router.get("/my/students/{student_id}/fees", response_model=ChildFees)
def child_fees(db: DbSession, current_user: CurrentUser, student_id: UUID):
    user = _me(db, current_user)
    return family.fees_page(db, user, fees_or_404(db, user, student_id))


@router.get("/my/students/{student_id}/fees/statement/pdf")
async def child_statement_pdf(
    db: DbSession,
    current_user: CurrentUser,
    student_id: UUID,
    inline: bool = Query(default=True),
):
    def _ctx():
        user = _me(db, current_user)
        mine = fees_or_404(db, user, student_id)
        return family.statement_pdf_ctx(db, user, mine), mine

    ctx, mine = await asyncio.to_thread(_ctx)
    pdf = await asyncio.to_thread(render_pdf, "fees/student_statement.html", ctx)
    name = _slug(f"fees-statement-{mine.student.full_name}")
    return pdf_response(pdf, f"{name}.pdf", inline=inline)


@router.get("/my/students/{student_id}/fees/bills/{bill_id}/pdf")
async def child_bill_pdf(
    db: DbSession,
    current_user: CurrentUser,
    student_id: UUID,
    bill_id: UUID,
    inline: bool = Query(default=True),
):
    def _ctx():
        user = _me(db, current_user)
        mine = fees_or_404(db, user, student_id)
        return family.bill_pdf_ctx(db, user, mine, bill_id), mine

    ctx, mine = await asyncio.to_thread(_ctx)
    pdf = await asyncio.to_thread(render_pdf, "accounting/invoice.html", ctx)
    number = ctx["invoice"].get("number") or "bill"
    name = _slug(f"fee-bill-{number}-{mine.student.full_name}")
    return pdf_response(pdf, f"{name}.pdf", inline=inline)


@router.get("/my/students/{student_id}/fees/receipts/{receipt_id}/pdf")
async def child_receipt_pdf(
    db: DbSession,
    current_user: CurrentUser,
    student_id: UUID,
    receipt_id: UUID,
    inline: bool = Query(default=True),
):
    def _ctx():
        user = _me(db, current_user)
        mine = fees_or_404(db, user, student_id)
        return family.receipt_pdf_ctx(db, user, mine, receipt_id)

    ctx = await asyncio.to_thread(_ctx)
    pdf = await asyncio.to_thread(render_pdf, "fees/receipt.html", ctx)
    name = _slug(f"receipt-{ctx['receipt'].number}")
    return pdf_response(pdf, f"{name}.pdf", inline=inline)


# ── Paying fees online (Phase 10) ────────────────────────────────────────────


def _fees_payer(db, current_user, student_id: UUID):
    user = _me(db, current_user)
    mine = fees_or_404(db, user, student_id)
    if not family.sections(db, user.company_id).fees:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Fees not found.")
    return user, mine


@router.get(
    "/my/students/{student_id}/fees/pay-options", response_model=fee_online.PayOptions
)
def child_pay_options(db: DbSession, current_user: CurrentUser, student_id: UUID):
    user, mine = _fees_payer(db, current_user, student_id)
    return fee_online.pay_options(db, mine.student, company_id=user.company_id)


@router.post("/my/students/{student_id}/fees/pay", response_model=StartOut)
def child_pay(
    db: DbSession,
    current_user: CurrentUser,
    student_id: UUID,
    data: fee_online.PayIn,
):
    """Start paying the child's bills online: answers the gateway's page to
    send the payer to."""
    user, mine = _fees_payer(db, current_user, student_id)
    return fee_online.start_from_portal(db, mine.student, data, user=user)


@router.get("/my/payments/{reference}", response_model=PayerStatus)
def my_payment(db: DbSession, current_user: CurrentUser, reference: str):
    """A payment of one of my children's fees, checked with the gateway if
    still pending (the page the gateway sends the payer back to)."""
    user = _me(db, current_user)
    ids = {m.student.id for m in my_students(db, user) if m.sees_fees}
    return fee_online.portal_payment(db, reference, ids)


@router.get("/my/students/{student_id}/exams", response_model=list[FamilyExamTimetable])
def child_exams(db: DbSession, current_user: CurrentUser, student_id: UUID):
    user = _me(db, current_user)
    return family.child_exams(db, user, student_or_404(db, user, student_id))


@router.get("/my/students/{student_id}/timetable", response_model=ChildTimetable)
def child_timetable(db: DbSession, current_user: CurrentUser, student_id: UUID):
    user = _me(db, current_user)
    return family.child_timetable(db, user, student_or_404(db, user, student_id))


# ══ Staff: accounts ═══════════════════════════════════════════════════════════


@router.get("/accounts", response_model=Page[AccountListItem], dependencies=[can_read])
def list_accounts(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(None, max_length=200),
    kind: PortalKind | None = Query(None),
    state: str | None = Query(None, pattern="^(invited|active|off)$"),
    sort: str | None = Query(None),
):
    query = account_services.accounts_query(
        db, company_id=company_id, q=q, kind=kind, state=state, sort=sort
    )
    return paginate_query(
        db, query, transformer=lambda rows: account_services.decorate(db, list(rows))
    )


@router.post("/accounts/invite", response_model=InviteResult, dependencies=[can_create])
def invite(
    db: DbSession, company_id: CurrentCompany, current_user: CurrentUser, data: InviteIn
):
    actor = current_user.get_uuid()
    if data.partner_id is not None:
        return account_services.invite_guardian(
            db, data.partner_id, company_id=company_id, actor_id=actor
        )
    return account_services.invite_student(
        db, data.student_id, company_id=company_id, actor_id=actor
    )


@router.post(
    "/accounts/bulk-invite", response_model=BulkInviteResult, dependencies=[can_create]
)
def bulk_invite(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    data: BulkInviteIn,
):
    return account_services.bulk_invite(
        db, data, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.post(
    "/accounts/bulk-delete", response_model=BulkResult, dependencies=[can_delete]
)
def bulk_delete_accounts(
    db: DbSession, company_id: CurrentCompany, current_user: CurrentUser, data: BulkIds
):
    return account_services.bulk_delete(
        db, data.ids, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.post(
    "/accounts/{user_id}/resend", response_model=InviteResult, dependencies=[can_update]
)
def resend(
    db: DbSession, company_id: CurrentCompany, current_user: CurrentUser, user_id: UUID
):
    return account_services.resend(
        db, user_id, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.post(
    "/accounts/{user_id}/switch-off",
    response_model=InviteResult,
    dependencies=[can_manage],
)
def switch_off(
    db: DbSession, company_id: CurrentCompany, current_user: CurrentUser, user_id: UUID
):
    return account_services.switch_off(
        db, user_id, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.post(
    "/accounts/{user_id}/switch-on",
    response_model=InviteResult,
    dependencies=[can_manage],
)
def switch_on(
    db: DbSession, company_id: CurrentCompany, current_user: CurrentUser, user_id: UUID
):
    return account_services.switch_on(
        db, user_id, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.get(
    "/students/{student_id}/access",
    response_model=StudentAccess,
    dependencies=[can_read],
)
def student_access(db: DbSession, company_id: CurrentCompany, student_id: UUID):
    return account_services.student_access(db, student_id, company_id=company_id)


@router.get(
    "/guardians/{partner_id}/access",
    response_model=AccessEntry,
    dependencies=[can_read],
)
def guardian_access(db: DbSession, company_id: CurrentCompany, partner_id: UUID):
    return account_services.guardian_access(db, partner_id, company_id=company_id)


# ══ Staff: announcements ══════════════════════════════════════════════════════


@router.get(
    "/announcements",
    response_model=Page[AnnouncementListItem],
    dependencies=[can_read],
)
def list_announcements(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(None, max_length=200),
    status_: AnnouncementStatus | None = Query(None, alias="status"),
    sort: str | None = Query(None),
):
    query = announcement_services.announcements_query(
        db, company_id=company_id, q=q, status_=status_, sort=sort
    )
    return paginate_query(
        db, query, transformer=lambda rows: announcement_services.decorate(list(rows))
    )


@router.post(
    "/announcements",
    response_model=AnnouncementOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[can_create],
)
def create_announcement(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    data: AnnouncementIn,
):
    return announcement_services.create_announcement(
        db, data, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.post(
    "/announcements/bulk-delete", response_model=BulkResult, dependencies=[can_delete]
)
def bulk_delete_announcements(db: DbSession, company_id: CurrentCompany, data: BulkIds):
    return announcement_services.bulk_delete(db, data.ids, company_id=company_id)


@router.get(
    "/announcements/{announcement_id}",
    response_model=AnnouncementOut,
    dependencies=[can_read],
)
def get_announcement(db: DbSession, company_id: CurrentCompany, announcement_id: UUID):
    return announcement_services.get_announcement(
        db, announcement_id, company_id=company_id
    )


@router.patch(
    "/announcements/{announcement_id}",
    response_model=AnnouncementOut,
    dependencies=[can_update],
)
def update_announcement(
    request: Request,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    announcement_id: UUID,
    data: AnnouncementUpdate,
):
    try:
        check_permission_now(db, current_user, request, APP, ["publish"])
        can_pub = True
    except HTTPException:
        can_pub = False
    return announcement_services.update_announcement(
        db,
        announcement_id,
        data,
        company_id=company_id,
        actor_id=current_user.get_uuid(),
        can_publish=can_pub,
    )


@router.post(
    "/announcements/{announcement_id}/publish",
    response_model=AnnouncementOut,
    dependencies=[can_publish],
)
def publish_announcement(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    announcement_id: UUID,
):
    out, send = announcement_services.publish(
        db, announcement_id, company_id=company_id, actor_id=current_user.get_uuid()
    )
    if send:
        _queue_email(out.id, company_id)
    return out


@router.post(
    "/announcements/{announcement_id}/withdraw",
    response_model=AnnouncementOut,
    dependencies=[can_publish],
)
def withdraw_announcement(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    announcement_id: UUID,
    data: WithdrawIn,
):
    return announcement_services.withdraw(
        db,
        announcement_id,
        data.reason,
        company_id=company_id,
        actor_id=current_user.get_uuid(),
    )


@router.post(
    "/announcements/{announcement_id}/to-draft",
    response_model=AnnouncementOut,
    dependencies=[can_update],
)
def announcement_to_draft(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    announcement_id: UUID,
):
    return announcement_services.to_draft(
        db, announcement_id, company_id=company_id, actor_id=current_user.get_uuid()
    )
