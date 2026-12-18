"""Exam timetables (Phase 12), mounted with the rest of Exams at
/api/v1/exams/exam-timetables. Everyone who reads Exams sees them; building,
publishing and deleting need ``schedule`` (Exams Manager)."""

import asyncio
import re
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from fastapi_pagination import Page
from fastapi_pagination.ext.sqlalchemy import paginate as paginate_query
from pydantic import BaseModel, Field, field_validator
from starlette import status

from api.v1.auth.dependencies import CurrentUser, require_permission
from core.dependencies import CurrentCompany, DbSession
from core.report_engine import pdf_response, render_pdf
from core.validators import clean_text

from .models import TimetableStatus
from .report_contexts import exam_timetable_pdf_ctx
from .schemas import (
    AssessmentsCreated,
    BulkDeleteResult,
    BulkIds,
    PublishIn,
    PublishResult,
    SittingClassOption,
    SittingIn,
    SittingOut,
    TimetableIn,
    TimetableListItem,
    TimetableOut,
    TimetablePatch,
)
from .services import timetables as services
from .services.common import Caller, caller_for

APP = "exams"
NO_CONTENT = status.HTTP_204_NO_CONTENT

router = APIRouter(prefix="/exam-timetables")

can_read = Depends(require_permission(APP, ["read"]))
can_schedule = Depends(require_permission(APP, ["schedule"]))


def get_caller(
    db: DbSession, company_id: CurrentCompany, current_user: CurrentUser
) -> Caller:
    return caller_for(db, company_id, current_user.get_uuid())


CallerDep = Annotated[Caller, Depends(get_caller)]


class ToDraftIn(BaseModel):
    reason: str = Field(max_length=500)

    @field_validator("reason", mode="before")
    @classmethod
    def _reason(cls, v):
        cleaned = clean_text(v) if isinstance(v, str) else v
        if not cleaned:
            raise ValueError("Reason is required.")
        return cleaned


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


@router.get("", response_model=Page[TimetableListItem], dependencies=[can_read])
def list_timetables(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(None, max_length=200),
    term_id: UUID | None = None,
    academic_year_id: UUID | None = None,
    status_filter: TimetableStatus | None = Query(None, alias="status"),
    sort: str | None = None,
):
    query = services.timetables_query(
        db,
        company_id=company_id,
        q=q,
        term_id=term_id,
        academic_year_id=academic_year_id,
        status_filter=status_filter,
        sort=sort,
    )
    return paginate_query(
        db, query, transformer=lambda rows: services.decorate(db, rows)
    )


@router.post(
    "",
    response_model=TimetableOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[can_schedule],
)
def create_timetable(
    db: DbSession, company_id: CurrentCompany, caller: CallerDep, data: TimetableIn
):
    return services.create_timetable(db, data, company_id=company_id, caller=caller)


@router.post(
    "/bulk-delete", response_model=BulkDeleteResult, dependencies=[can_schedule]
)
def bulk_delete_timetables(db: DbSession, company_id: CurrentCompany, data: BulkIds):
    return services.bulk_delete(db, data.ids, company_id=company_id)


@router.get("/{timetable_id}", response_model=TimetableOut, dependencies=[can_read])
def get_timetable(
    db: DbSession, company_id: CurrentCompany, caller: CallerDep, timetable_id: UUID
):
    tt = services.get_timetable(db, timetable_id, company_id=company_id)
    return services.timetable_out(db, tt, caller)


@router.patch(
    "/{timetable_id}", response_model=TimetableOut, dependencies=[can_schedule]
)
def update_timetable(
    db: DbSession,
    company_id: CurrentCompany,
    caller: CallerDep,
    timetable_id: UUID,
    data: TimetablePatch,
):
    return services.update_timetable(
        db, timetable_id, data, company_id=company_id, caller=caller
    )


@router.delete("/{timetable_id}", status_code=NO_CONTENT, dependencies=[can_schedule])
def delete_timetable(db: DbSession, company_id: CurrentCompany, timetable_id: UUID):
    services.delete_timetable(db, timetable_id, company_id=company_id)
    return Response(status_code=NO_CONTENT)


@router.get(
    "/{timetable_id}/class-options",
    response_model=list[SittingClassOption],
    dependencies=[can_read],
)
def class_options(
    db: DbSession, company_id: CurrentCompany, timetable_id: UUID, subject_id: UUID
):
    return services.class_options(db, timetable_id, subject_id, company_id=company_id)


@router.post(
    "/{timetable_id}/sittings",
    response_model=SittingOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[can_schedule],
)
def add_sitting(
    db: DbSession,
    company_id: CurrentCompany,
    caller: CallerDep,
    timetable_id: UUID,
    data: SittingIn,
):
    return services.save_sitting(
        db, timetable_id, data, company_id=company_id, caller=caller
    )


@router.put(
    "/{timetable_id}/sittings/{sitting_id}",
    response_model=SittingOut,
    dependencies=[can_schedule],
)
def update_sitting(
    db: DbSession,
    company_id: CurrentCompany,
    caller: CallerDep,
    timetable_id: UUID,
    sitting_id: UUID,
    data: SittingIn,
):
    return services.save_sitting(
        db,
        timetable_id,
        data,
        company_id=company_id,
        caller=caller,
        sitting_id=sitting_id,
    )


@router.delete(
    "/{timetable_id}/sittings/{sitting_id}",
    status_code=NO_CONTENT,
    dependencies=[can_schedule],
)
def delete_sitting(
    db: DbSession,
    company_id: CurrentCompany,
    caller: CallerDep,
    timetable_id: UUID,
    sitting_id: UUID,
):
    services.delete_sitting(
        db, timetable_id, sitting_id, company_id=company_id, caller=caller
    )
    return Response(status_code=NO_CONTENT)


@router.post(
    "/{timetable_id}/create-assessments",
    response_model=AssessmentsCreated,
    dependencies=[can_schedule],
)
def create_assessments(
    db: DbSession, company_id: CurrentCompany, caller: CallerDep, timetable_id: UUID
):
    return services.create_missing_assessments(
        db, timetable_id, company_id=company_id, caller=caller
    )


@router.post(
    "/{timetable_id}/publish",
    response_model=PublishResult,
    dependencies=[can_schedule],
)
def publish_timetable(
    db: DbSession,
    company_id: CurrentCompany,
    caller: CallerDep,
    timetable_id: UUID,
    data: PublishIn,
):
    return services.publish(
        db, timetable_id, data, company_id=company_id, caller=caller
    )


@router.post(
    "/{timetable_id}/to-draft",
    response_model=TimetableOut,
    dependencies=[can_schedule],
)
def timetable_to_draft(
    db: DbSession,
    company_id: CurrentCompany,
    caller: CallerDep,
    timetable_id: UUID,
    data: ToDraftIn,
):
    return services.to_draft(
        db, timetable_id, data.reason, company_id=company_id, caller=caller
    )


@router.get("/{timetable_id}/pdf", dependencies=[can_read])
async def timetable_pdf(
    db: DbSession,
    company_id: CurrentCompany,
    timetable_id: UUID,
    by: Literal["overview", "class", "room", "invigilator"] = "overview",
    ref_id: UUID | None = None,
    inline: bool = Query(default=True),
):
    def _ctx():
        tt = services.get_timetable(db, timetable_id, company_id=company_id)
        views = services.sitting_views(db, tt, list(tt.sittings))
        return tt.name, exam_timetable_pdf_ctx(
            db,
            company_id=company_id,
            timetable=tt,
            views=views,
            by=by,
            ref_id=ref_id,
        )

    name, ctx = await asyncio.to_thread(_ctx)
    pdf = await asyncio.to_thread(render_pdf, "exams/exam_timetable.html", ctx)
    return pdf_response(pdf, f"{_slug(name)}-{by}.pdf", inline=inline)
