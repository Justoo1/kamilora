"""Attendance API, mounted at /api/v1/attendance.

Static paths (``/registers/bulk-delete``) are declared before the
``/{id}`` routes they share a prefix with.
"""

import asyncio
import re
from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi_pagination import Page
from fastapi_pagination.ext.sqlalchemy import paginate as paginate_query
from starlette import status
from starlette.concurrency import run_in_threadpool

from api.v1.auth.dependencies import (
    CurrentUser,
    check_permission_now,
    require_permission,
)
from core.dependencies import CurrentCompany, DbSession
from core.report_engine import pdf_response, render_pdf

from .report_contexts import class_summary_pdf_ctx, lessons_missed_pdf_ctx
from .schemas import (
    AttSettingsIn,
    AttSettingsOut,
    BulkDeleteResult,
    BulkIds,
    ClassSummary,
    DayBoard,
    LessonDay,
    LessonRegisterListItem,
    LessonSheet,
    LessonsMissed,
    RegisterListItem,
    Sheet,
    SheetSave,
    StudentSummary,
    UnmarkedLessons,
)
from .services import lesson_reports, lessons, summaries
from .services import registers as register_services
from .services import settings as settings_services
from .services.common import today
from .services.offline import AttendanceBundle, Scope, attendance_bundle

APP = "attendance"

router = APIRouter()

can_read = Depends(require_permission(APP, ["read"]))
can_delete = Depends(require_permission(APP, ["delete"]))
can_configure = Depends(require_permission(APP, ["configure"]))

NO_CONTENT = status.HTTP_204_NO_CONTENT


# ── Registers ─────────────────────────────────────────────────────────────────


@router.get(
    "/registers", response_model=Page[RegisterListItem], dependencies=[can_read]
)
def list_registers(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(None, max_length=200),
    class_id: UUID | None = None,
    term_id: UUID | None = None,
    academic_year_id: UUID | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    sort: str | None = None,
):
    query = register_services.registers_query(
        db,
        company_id=company_id,
        q=q,
        class_id=class_id,
        term_id=term_id,
        academic_year_id=academic_year_id,
        date_from=date_from,
        date_to=date_to,
        sort=sort,
    )
    return paginate_query(
        db, query, transformer=lambda rows: register_services.decorate(db, rows)
    )


@router.post(
    "/registers/bulk-delete", response_model=BulkDeleteResult, dependencies=[can_delete]
)
def bulk_delete_registers(
    db: DbSession, company_id: CurrentCompany, current_user: CurrentUser, data: BulkIds
):
    return register_services.bulk_delete_registers(
        db, data.ids, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.delete(
    "/registers/{register_id}", status_code=NO_CONTENT, dependencies=[can_delete]
)
def delete_register(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    register_id: UUID,
):
    register_services.delete_register(
        db, register_id, company_id=company_id, actor_id=current_user.get_uuid()
    )
    return Response(status_code=NO_CONTENT)


# ── The sheet: one class, one day ─────────────────────────────────────────────


@router.get("/sheet", response_model=Sheet, dependencies=[can_read])
def get_sheet(
    db: DbSession,
    company_id: CurrentCompany,
    class_id: UUID,
    date: date | None = None,
):
    day = date or today(db, company_id)
    return register_services.get_sheet(db, class_id, day, company_id=company_id)


@router.put("/sheet", response_model=Sheet, dependencies=[can_read])
async def save_sheet(
    request: Request,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    data: SheetSave,
    class_id: UUID,
    date: date,
):
    """Take the register (``create``) or correct it (``update``)."""

    def _save():
        exists = register_services.register_exists(
            db, class_id, date, company_id=company_id
        )
        check_permission_now(
            db, current_user, request, APP, ["update" if exists else "create"]
        )
        return register_services.save_sheet(
            db,
            class_id,
            date,
            data,
            company_id=company_id,
            actor_id=current_user.get_uuid(),
        )

    return await run_in_threadpool(_save)


# ── The day's board and summaries ─────────────────────────────────────────────


@router.get("/day", response_model=DayBoard, dependencies=[can_read])
def day_board(db: DbSession, company_id: CurrentCompany, date: date | None = None):
    return summaries.day_board(db, company_id=company_id, day=date)


@router.get("/summary/class", response_model=ClassSummary, dependencies=[can_read])
def class_summary(
    db: DbSession,
    company_id: CurrentCompany,
    class_id: UUID,
    term_id: UUID | None = None,
    sort: str | None = None,
):
    return summaries.class_summary(
        db, company_id=company_id, class_id=class_id, term_id=term_id, sort=sort
    )


@router.get("/summary/student", response_model=StudentSummary, dependencies=[can_read])
def student_summary(
    db: DbSession,
    company_id: CurrentCompany,
    student_id: UUID,
    academic_year_id: UUID | None = None,
):
    return summaries.student_summary(
        db,
        company_id=company_id,
        student_id=student_id,
        academic_year_id=academic_year_id,
    )


# No ".pdf" on the path: download managers take over any URL ending in .pdf
# and the page's Print button fails (core/report_engine.pdf_response).
@router.get("/reports/class-summary/pdf", dependencies=[can_read])
async def class_summary_pdf(
    db: DbSession,
    company_id: CurrentCompany,
    class_id: UUID,
    term_id: UUID | None = None,
    sort: str | None = None,
    inline: bool = Query(default=True),
):
    ctx = await asyncio.to_thread(
        class_summary_pdf_ctx,
        db,
        company_id=company_id,
        class_id=class_id,
        term_id=term_id,
        sort=sort,
    )
    pdf = await asyncio.to_thread(render_pdf, "attendance/class_summary.html", ctx)
    name = re.sub(r"[^a-z0-9]+", "-", ctx["summary"].class_name.lower()).strip("-")
    return pdf_response(pdf, f"attendance-{name}.pdf", inline=inline)


# ── Settings ──────────────────────────────────────────────────────────────────


@router.get("/settings", response_model=AttSettingsOut, dependencies=[can_read])
def get_settings(db: DbSession, company_id: CurrentCompany):
    return settings_services.get_settings(db, company_id=company_id)


@router.put("/settings", response_model=AttSettingsOut, dependencies=[can_configure])
def update_settings(db: DbSession, company_id: CurrentCompany, data: AttSettingsIn):
    return settings_services.update_settings(db, data, company_id=company_id)


# ── Lessons ───────────────────────────────────────────────────────────────────


@router.get("/lessons", response_model=LessonDay, dependencies=[can_read])
def day_lessons(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    date: date | None = None,
    mine: bool = False,
    class_id: UUID | None = None,
    taken: bool | None = None,
    q: str | None = Query(None, max_length=200),
    sort: str | None = None,
    page: int = Query(1, ge=1, le=10_000),
    size: int = Query(50, ge=1, le=200),
):
    """The lessons of a day, taken or not."""
    caller = settings_services.caller_for(db, company_id, current_user.get_uuid())
    return lessons.day_lessons(
        db,
        company_id=company_id,
        caller=caller,
        day=date,
        mine=mine,
        class_id=class_id,
        taken=taken,
        q=q,
        sort=sort,
        page=page,
        size=size,
    )


@router.get("/lesson-sheet", response_model=LessonSheet, dependencies=[can_read])
def get_lesson_sheet(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    class_id: UUID,
    period_id: UUID,
    date: date | None = None,
):
    caller = settings_services.caller_for(db, company_id, current_user.get_uuid())
    return lessons.get_lesson_sheet(
        db,
        class_id,
        date or today(db, company_id),
        period_id,
        company_id=company_id,
        caller=caller,
    )


@router.put("/lesson-sheet", response_model=LessonSheet, dependencies=[can_read])
async def save_lesson_sheet(
    request: Request,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    data: SheetSave,
    class_id: UUID,
    period_id: UUID,
    date: date,
):
    """Take a lesson's register (``create``) or correct it (``update``): the
    lesson's teacher, or anyone with ``any_lesson``."""

    def _save():
        exists = lessons.lesson_register_exists(
            db, class_id, date, period_id, company_id=company_id
        )
        check_permission_now(
            db, current_user, request, APP, ["update" if exists else "create"]
        )
        caller = settings_services.caller_for(db, company_id, current_user.get_uuid())
        return lessons.save_lesson_sheet(
            db,
            class_id,
            date,
            period_id,
            data,
            company_id=company_id,
            caller=caller,
        )

    return await run_in_threadpool(_save)


@router.get(
    "/lesson-registers",
    response_model=Page[LessonRegisterListItem],
    dependencies=[can_read],
)
def list_lesson_registers(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(None, max_length=200),
    class_id: UUID | None = None,
    term_id: UUID | None = None,
    academic_year_id: UUID | None = None,
    teacher_id: UUID | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    sort: str | None = None,
):
    query = lessons.lesson_registers_query(
        db,
        company_id=company_id,
        q=q,
        class_id=class_id,
        term_id=term_id,
        academic_year_id=academic_year_id,
        teacher_id=teacher_id,
        date_from=date_from,
        date_to=date_to,
        sort=sort,
    )
    return paginate_query(
        db, query, transformer=lambda rows: lessons.decorate(db, rows)
    )


@router.post(
    "/lesson-registers/bulk-delete",
    response_model=BulkDeleteResult,
    dependencies=[can_delete],
)
def bulk_delete_lesson_registers(
    db: DbSession, company_id: CurrentCompany, current_user: CurrentUser, data: BulkIds
):
    return lessons.bulk_delete_lesson_registers(
        db, data.ids, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.delete(
    "/lesson-registers/{register_id}",
    status_code=NO_CONTENT,
    dependencies=[can_delete],
)
def delete_lesson_register(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    register_id: UUID,
):
    lessons.delete_lesson_register(
        db, register_id, company_id=company_id, actor_id=current_user.get_uuid()
    )
    return Response(status_code=NO_CONTENT)


@router.get(
    "/reports/lessons-missed", response_model=LessonsMissed, dependencies=[can_read]
)
def lessons_missed(
    db: DbSession,
    company_id: CurrentCompany,
    class_id: UUID,
    term_id: UUID | None = None,
    sort: str | None = None,
):
    return lesson_reports.lessons_missed(
        db, company_id=company_id, class_id=class_id, term_id=term_id, sort=sort
    )


@router.get("/reports/lessons-missed/pdf", dependencies=[can_read])
async def lessons_missed_pdf(
    db: DbSession,
    company_id: CurrentCompany,
    class_id: UUID,
    term_id: UUID | None = None,
    sort: str | None = None,
    inline: bool = Query(default=True),
):
    ctx = await asyncio.to_thread(
        lessons_missed_pdf_ctx,
        db,
        company_id=company_id,
        class_id=class_id,
        term_id=term_id,
        sort=sort,
    )
    pdf = await asyncio.to_thread(render_pdf, "attendance/lessons_missed.html", ctx)
    name = re.sub(r"[^a-z0-9]+", "-", ctx["missed"].class_name.lower()).strip("-")
    return pdf_response(pdf, f"lessons-missed-{name}.pdf", inline=inline)


@router.get(
    "/reports/unmarked-lessons",
    response_model=UnmarkedLessons,
    dependencies=[can_read],
)
def unmarked_lessons(
    db: DbSession,
    company_id: CurrentCompany,
    date_from: date | None = None,
    date_to: date | None = None,
    teacher_id: UUID | None = None,
    class_id: UUID | None = None,
    q: str | None = Query(None, max_length=200),
    sort: str | None = None,
    page: int = Query(1, ge=1, le=10_000),
    size: int = Query(50, ge=1, le=200),
):
    return lessons.unmarked_lessons(
        db,
        company_id=company_id,
        date_from=date_from,
        date_to=date_to,
        teacher_id=teacher_id,
        class_id=class_id,
        q=q,
        sort=sort,
        page=page,
        size=size,
    )


# ── Working with no connection ────────────────────────────────────────────────


@router.get("/offline/bundle", response_model=AttendanceBundle, dependencies=[can_read])
def offline_bundle(
    request: Request,
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    scope: Scope = "mine",
):
    """The saved registers a device keeps for its classes."""

    def _may(verb: str) -> bool:
        try:
            check_permission_now(db, current_user, request, APP, [verb])
        except HTTPException:
            return False
        return True

    return attendance_bundle(
        db,
        company_id=company_id,
        user_id=current_user.get_uuid(),
        scope=scope,
        can_create=_may("create"),
        can_update=_may("update"),
    )
