"""Exams API, mounted at /api/v1/exams.

Static paths (``/assessments/bulk-delete``, ``/report-sets/bulk-create``)
are declared before the ``/{id}`` routes they share a prefix with. Routes
that create or change work on a class subject or a class also check, in the
service, that the caller teaches it (``services.common.Caller``) unless they
hold ``any_class``.
"""

import asyncio
import re
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile
from fastapi_pagination import Page
from fastapi_pagination.ext.sqlalchemy import paginate as paginate_query
from starlette import status

from api.v1.auth.dependencies import CurrentUser, require_permission
from core.dependencies import CurrentCompany, DbSession
from core.report_engine import pdf_response, render_pdf

from .models import CommentKind, ExmStudentReport, ReportStatus
from .report_contexts import broadsheet_pdf_ctx, card_pdf_ctx
from .schemas import (
    AssessmentIn,
    AssessmentOut,
    AssessmentPatch,
    AssessmentTypeIn,
    AssessmentTypeOut,
    AssessmentTypePatch,
    Broadsheet,
    BulkCreated,
    BulkDeleteResult,
    BulkIds,
    ClassSubjectOption,
    CommentTemplateIn,
    CommentTemplateOut,
    CommentTemplatePatch,
    Dashboard,
    EmailResult,
    FillComments,
    FillResult,
    ImportOutcome,
    ReopenIn,
    ReportSetBulkCreate,
    ReportSetCreate,
    ReportSetListItem,
    ReportSetOut,
    ScaleIn,
    ScaleListItem,
    ScaleOut,
    SettingsIn,
    SettingsOut,
    Sheet,
    SheetSave,
    StudentReportPatch,
    StudentReportRow,
    StudentResults,
)
from .services import assessments as assessment_services
from .services import broadsheet as broadsheet_services
from .services import config as config_services
from .services import reports as report_services
from .services import scores_xlsx
from .services import sheet as sheet_services
from .services.common import Caller, caller_for, conflict
from .services.dashboard import dashboard as build_dashboard
from .services.offline import ExamsBundle, Scope, exams_bundle

APP = "exams"

router = APIRouter()

can_read = Depends(require_permission(APP, ["read"]))
can_create = Depends(require_permission(APP, ["create"]))
can_update = Depends(require_permission(APP, ["update"]))
can_delete = Depends(require_permission(APP, ["delete"]))
can_configure = Depends(require_permission(APP, ["configure"]))
can_publish = Depends(require_permission(APP, ["publish"]))

NO_CONTENT = status.HTTP_204_NO_CONTENT
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def get_caller(
    db: DbSession, company_id: CurrentCompany, current_user: CurrentUser
) -> Caller:
    return caller_for(db, company_id, current_user.get_uuid())


CallerDep = Annotated[Caller, Depends(get_caller)]


def _xlsx(content: bytes, filename: str) -> Response:
    return Response(
        content=content,
        media_type=XLSX_MIME,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


# ── Dashboard ─────────────────────────────────────────────────────────────────


@router.get("/dashboard", response_model=Dashboard, dependencies=[can_read])
def dashboard(
    db: DbSession,
    company_id: CurrentCompany,
    caller: CallerDep,
    term_id: UUID | None = None,
):
    return build_dashboard(db, company_id=company_id, caller=caller, term_id=term_id)


# ── Settings ──────────────────────────────────────────────────────────────────


@router.get("/settings", response_model=SettingsOut, dependencies=[can_read])
def get_settings(db: DbSession, company_id: CurrentCompany):
    return config_services.get_settings(db, company_id=company_id)


@router.put("/settings", response_model=SettingsOut, dependencies=[can_configure])
def update_settings(db: DbSession, company_id: CurrentCompany, data: SettingsIn):
    return config_services.update_settings(db, data, company_id=company_id)


# ── Assessment types ──────────────────────────────────────────────────────────


@router.get(
    "/assessment-types", response_model=list[AssessmentTypeOut], dependencies=[can_read]
)
def list_types(
    db: DbSession, company_id: CurrentCompany, include_inactive: bool = False
):
    return config_services.list_types(
        db, company_id=company_id, include_inactive=include_inactive
    )


@router.post(
    "/assessment-types",
    response_model=AssessmentTypeOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[can_configure],
)
def create_type(db: DbSession, company_id: CurrentCompany, data: AssessmentTypeIn):
    return config_services.create_type(db, data, company_id=company_id)


@router.patch(
    "/assessment-types/{type_id}",
    response_model=AssessmentTypeOut,
    dependencies=[can_configure],
)
def update_type(
    db: DbSession, company_id: CurrentCompany, type_id: UUID, data: AssessmentTypePatch
):
    return config_services.update_type(db, type_id, data, company_id=company_id)


@router.delete(
    "/assessment-types/{type_id}", status_code=NO_CONTENT, dependencies=[can_configure]
)
def delete_type(db: DbSession, company_id: CurrentCompany, type_id: UUID):
    config_services.delete_type(db, type_id, company_id=company_id)
    return Response(status_code=NO_CONTENT)


# ── Grading scales ────────────────────────────────────────────────────────────


@router.get(
    "/grading-scales", response_model=list[ScaleListItem], dependencies=[can_read]
)
def list_scales(db: DbSession, company_id: CurrentCompany):
    return config_services.list_scales(db, company_id=company_id)


@router.post(
    "/grading-scales",
    response_model=ScaleOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[can_configure],
)
def create_scale(
    db: DbSession, company_id: CurrentCompany, current_user: CurrentUser, data: ScaleIn
):
    return config_services.create_scale(
        db, data, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.get(
    "/grading-scales/{scale_id}", response_model=ScaleOut, dependencies=[can_read]
)
def get_scale(db: DbSession, company_id: CurrentCompany, scale_id: UUID):
    return config_services.get_scale(db, scale_id, company_id=company_id)


@router.put(
    "/grading-scales/{scale_id}", response_model=ScaleOut, dependencies=[can_configure]
)
def update_scale(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    scale_id: UUID,
    data: ScaleIn,
):
    return config_services.update_scale(
        db, scale_id, data, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.delete(
    "/grading-scales/{scale_id}", status_code=NO_CONTENT, dependencies=[can_configure]
)
def delete_scale(db: DbSession, company_id: CurrentCompany, scale_id: UUID):
    config_services.delete_scale(db, scale_id, company_id=company_id)
    return Response(status_code=NO_CONTENT)


# ── Comment bank ──────────────────────────────────────────────────────────────


@router.get(
    "/comment-templates",
    response_model=list[CommentTemplateOut],
    dependencies=[can_read],
)
def list_templates(
    db: DbSession,
    company_id: CurrentCompany,
    kind: CommentKind | None = None,
    include_inactive: bool = False,
):
    return config_services.list_templates(
        db, company_id=company_id, kind=kind, include_inactive=include_inactive
    )


@router.post(
    "/comment-templates",
    response_model=CommentTemplateOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[can_configure],
)
def create_template(db: DbSession, company_id: CurrentCompany, data: CommentTemplateIn):
    return config_services.create_template(db, data, company_id=company_id)


@router.patch(
    "/comment-templates/{template_id}",
    response_model=CommentTemplateOut,
    dependencies=[can_configure],
)
def update_template(
    db: DbSession,
    company_id: CurrentCompany,
    template_id: UUID,
    data: CommentTemplatePatch,
):
    return config_services.update_template(db, template_id, data, company_id=company_id)


@router.delete(
    "/comment-templates/{template_id}",
    status_code=NO_CONTENT,
    dependencies=[can_configure],
)
def delete_template(db: DbSession, company_id: CurrentCompany, template_id: UUID):
    config_services.delete_template(db, template_id, company_id=company_id)
    return Response(status_code=NO_CONTENT)


# ── Class subjects ────────────────────────────────────────────────────────────


@router.get(
    "/class-subjects/options",
    response_model=list[ClassSubjectOption],
    dependencies=[can_read],
)
def class_subject_options(
    db: DbSession,
    company_id: CurrentCompany,
    caller: CallerDep,
    term_id: UUID | None = None,
    academic_year_id: UUID | None = None,
    class_id: UUID | None = None,
    mine: bool = False,
):
    return assessment_services.class_subject_options(
        db,
        company_id=company_id,
        caller=caller,
        term_id=term_id,
        academic_year_id=academic_year_id,
        class_id=class_id,
        mine=mine,
    )


# ── Assessments ───────────────────────────────────────────────────────────────


@router.get("/assessments", response_model=Page[AssessmentOut], dependencies=[can_read])
def list_assessments(
    db: DbSession,
    company_id: CurrentCompany,
    caller: CallerDep,
    q: str | None = Query(None, max_length=200),
    class_id: UUID | None = None,
    class_subject_id: UUID | None = None,
    subject_id: UUID | None = None,
    term_id: UUID | None = None,
    academic_year_id: UUID | None = None,
    type_id: UUID | None = None,
    mine: bool = False,
    sort: str | None = None,
):
    query = assessment_services.assessments_query(
        db,
        company_id=company_id,
        caller=caller,
        q=q,
        class_id=class_id,
        class_subject_id=class_subject_id,
        subject_id=subject_id,
        term_id=term_id,
        academic_year_id=academic_year_id,
        type_id=type_id,
        mine=mine,
        sort=sort,
    )
    return paginate_query(
        db,
        query,
        transformer=lambda rows: assessment_services.decorate(db, rows, caller),
    )


@router.post(
    "/assessments",
    response_model=AssessmentOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[can_create],
)
def create_assessment(
    db: DbSession, company_id: CurrentCompany, caller: CallerDep, data: AssessmentIn
):
    return assessment_services.create_assessment(
        db, data, company_id=company_id, caller=caller
    )


@router.post(
    "/assessments/bulk-delete",
    response_model=BulkDeleteResult,
    dependencies=[can_delete],
)
def bulk_delete_assessments(
    db: DbSession, company_id: CurrentCompany, current_user: CurrentUser, data: BulkIds
):
    return assessment_services.bulk_delete_assessments(
        db, data.ids, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.get(
    "/assessments/{assessment_id}",
    response_model=AssessmentOut,
    dependencies=[can_read],
)
def get_assessment(
    db: DbSession, company_id: CurrentCompany, caller: CallerDep, assessment_id: UUID
):
    row = assessment_services.get_assessment(db, assessment_id, company_id=company_id)
    return assessment_services.assessment_out(db, row, caller)


@router.patch(
    "/assessments/{assessment_id}",
    response_model=AssessmentOut,
    dependencies=[can_update],
)
def update_assessment(
    db: DbSession,
    company_id: CurrentCompany,
    caller: CallerDep,
    assessment_id: UUID,
    data: AssessmentPatch,
):
    return assessment_services.update_assessment(
        db, assessment_id, data, company_id=company_id, caller=caller
    )


@router.delete(
    "/assessments/{assessment_id}", status_code=NO_CONTENT, dependencies=[can_delete]
)
def delete_assessment(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    assessment_id: UUID,
):
    assessment_services.delete_assessment(
        db, assessment_id, company_id=company_id, actor_id=current_user.get_uuid()
    )
    return Response(status_code=NO_CONTENT)


# ── Score sheet ───────────────────────────────────────────────────────────────


@router.get("/sheet", response_model=Sheet, dependencies=[can_read])
def get_sheet(
    db: DbSession,
    company_id: CurrentCompany,
    caller: CallerDep,
    class_subject_id: UUID,
    term_id: UUID,
):
    return sheet_services.get_sheet(
        db, class_subject_id, term_id, company_id=company_id, caller=caller
    )


@router.put("/sheet", response_model=Sheet, dependencies=[can_update])
def save_sheet(
    db: DbSession,
    company_id: CurrentCompany,
    caller: CallerDep,
    class_subject_id: UUID,
    term_id: UUID,
    data: SheetSave,
):
    return sheet_services.save_sheet(
        db, class_subject_id, term_id, data, company_id=company_id, caller=caller
    )


@router.get("/sheet/export", dependencies=[can_read])
def export_sheet(
    db: DbSession, company_id: CurrentCompany, class_subject_id: UUID, term_id: UUID
):
    content, filename = scores_xlsx.export_sheet(
        db, class_subject_id, term_id, company_id=company_id
    )
    return _xlsx(content, filename)


@router.post(
    "/sheet/import/check", response_model=ImportOutcome, dependencies=[can_update]
)
async def check_sheet_import(
    db: DbSession,
    company_id: CurrentCompany,
    caller: CallerDep,
    class_subject_id: UUID,
    term_id: UUID,
    file: UploadFile = File(...),
):
    return await scores_xlsx.check_file(
        db, class_subject_id, term_id, file, company_id=company_id, caller=caller
    )


@router.post("/sheet/import", response_model=ImportOutcome, dependencies=[can_update])
async def import_sheet(
    db: DbSession,
    company_id: CurrentCompany,
    caller: CallerDep,
    class_subject_id: UUID,
    term_id: UUID,
    file: UploadFile = File(...),
):
    return await scores_xlsx.import_file(
        db, class_subject_id, term_id, file, company_id=company_id, caller=caller
    )


# ── Results ───────────────────────────────────────────────────────────────────


@router.get("/results/class", response_model=Broadsheet, dependencies=[can_read])
def class_results(
    db: DbSession, company_id: CurrentCompany, class_id: UUID, term_id: UUID
):
    return broadsheet_services.broadsheet(db, class_id, term_id, company_id=company_id)


# No ".pdf" on the path: download managers take over any URL ending in .pdf
# and the page's Print button fails (core/report_engine.pdf_response).
@router.get("/results/class/pdf", dependencies=[can_read])
async def class_results_pdf(
    db: DbSession,
    company_id: CurrentCompany,
    class_id: UUID,
    term_id: UUID,
    inline: bool = Query(default=True),
):
    def _ctx():
        sheet = broadsheet_services.broadsheet(
            db, class_id, term_id, company_id=company_id
        )
        return broadsheet_pdf_ctx(db, company_id=company_id, sheet=sheet)

    ctx = await asyncio.to_thread(_ctx)
    pdf = await asyncio.to_thread(render_pdf, "exams/broadsheet.html", ctx)
    sheet = ctx["sheet"]
    name = _slug(f"broadsheet-{sheet.school_class.name}-{sheet.term.name}")
    return pdf_response(pdf, f"{name}.pdf", inline=inline)


@router.get("/results/class/xlsx", dependencies=[can_read])
def class_results_xlsx(
    db: DbSession, company_id: CurrentCompany, class_id: UUID, term_id: UUID
):
    sheet = broadsheet_services.broadsheet(db, class_id, term_id, company_id=company_id)
    content, filename = broadsheet_services.broadsheet_xlsx(sheet)
    return _xlsx(content, filename)


@router.get("/results/student", response_model=StudentResults, dependencies=[can_read])
def student_results(
    db: DbSession,
    company_id: CurrentCompany,
    student_id: UUID,
    academic_year_id: UUID | None = None,
):
    return broadsheet_services.student_results(
        db, student_id, company_id=company_id, academic_year_id=academic_year_id
    )


# ── Term reports ──────────────────────────────────────────────────────────────


@router.get(
    "/report-sets", response_model=Page[ReportSetListItem], dependencies=[can_read]
)
def list_report_sets(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(None, max_length=200),
    academic_year_id: UUID | None = None,
    term_id: UUID | None = None,
    class_id: UUID | None = None,
    status: ReportStatus | None = None,
    sort: str | None = None,
):
    query = report_services.report_sets_query(
        db,
        company_id=company_id,
        q=q,
        academic_year_id=academic_year_id,
        term_id=term_id,
        class_id=class_id,
        status=status,
        sort=sort,
    )
    return paginate_query(
        db, query, transformer=lambda rows: report_services.decorate(db, rows)
    )


@router.post(
    "/report-sets",
    response_model=ReportSetOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[can_update],
)
def create_report_set(
    db: DbSession, company_id: CurrentCompany, caller: CallerDep, data: ReportSetCreate
):
    return report_services.create_report_set(
        db, data, company_id=company_id, caller=caller
    )


@router.post(
    "/report-sets/bulk-create", response_model=BulkCreated, dependencies=[can_publish]
)
def bulk_create_report_sets(
    db: DbSession,
    company_id: CurrentCompany,
    caller: CallerDep,
    data: ReportSetBulkCreate,
):
    created = report_services.bulk_create(
        db, data.term_id, company_id=company_id, caller=caller
    )
    return BulkCreated(created=created)


@router.post(
    "/report-sets/bulk-delete",
    response_model=BulkDeleteResult,
    dependencies=[can_delete],
)
def bulk_delete_report_sets(
    db: DbSession, company_id: CurrentCompany, current_user: CurrentUser, data: BulkIds
):
    return report_services.bulk_delete(
        db, data.ids, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.get(
    "/report-sets/{set_id}", response_model=ReportSetOut, dependencies=[can_read]
)
def get_report_set(
    db: DbSession, company_id: CurrentCompany, caller: CallerDep, set_id: UUID
):
    return report_services.get_report_set(
        db, set_id, company_id=company_id, caller=caller
    )


@router.delete(
    "/report-sets/{set_id}", status_code=NO_CONTENT, dependencies=[can_delete]
)
def delete_report_set(
    db: DbSession, company_id: CurrentCompany, current_user: CurrentUser, set_id: UUID
):
    report_services.delete_report_set(
        db, set_id, company_id=company_id, actor_id=current_user.get_uuid()
    )
    return Response(status_code=NO_CONTENT)


@router.patch(
    "/report-sets/{set_id}/reports/{report_id}",
    response_model=StudentReportRow,
    dependencies=[can_update],
)
def update_report(
    db: DbSession,
    company_id: CurrentCompany,
    caller: CallerDep,
    set_id: UUID,
    report_id: UUID,
    data: StudentReportPatch,
):
    return report_services.update_report(
        db, set_id, report_id, data, company_id=company_id, caller=caller
    )


@router.post(
    "/report-sets/{set_id}/fill-comments",
    response_model=FillResult,
    dependencies=[can_update],
)
def fill_comments(
    db: DbSession,
    company_id: CurrentCompany,
    caller: CallerDep,
    set_id: UUID,
    data: FillComments,
):
    return report_services.fill_comments(
        db, set_id, data, company_id=company_id, caller=caller
    )


@router.post(
    "/report-sets/{set_id}/publish",
    response_model=ReportSetOut,
    dependencies=[can_publish],
)
def publish_report_set(
    db: DbSession, company_id: CurrentCompany, caller: CallerDep, set_id: UUID
):
    return report_services.publish(db, set_id, company_id=company_id, caller=caller)


@router.post(
    "/report-sets/{set_id}/reopen",
    response_model=ReportSetOut,
    dependencies=[can_publish],
)
def reopen_report_set(
    db: DbSession,
    company_id: CurrentCompany,
    caller: CallerDep,
    set_id: UUID,
    data: ReopenIn,
):
    return report_services.reopen(
        db, set_id, data.reason, company_id=company_id, caller=caller
    )


@router.post(
    "/report-sets/{set_id}/email",
    response_model=EmailResult,
    dependencies=[can_publish],
)
def email_report_cards(db: DbSession, company_id: CurrentCompany, set_id: UUID):
    return report_services.email_cards(db, set_id, company_id=company_id)


@router.get("/report-sets/{set_id}/pdf", dependencies=[can_read])
async def report_set_pdf(
    db: DbSession,
    company_id: CurrentCompany,
    set_id: UUID,
    inline: bool = Query(default=True),
):
    def _ctx():
        rs = report_services.get_set(db, set_id, company_id=company_id)
        if rs.status != ReportStatus.published:
            # A draft's roster is brought up to date before printing.
            report_services.sync_reports(
                db,
                rs,
                report_services.class_roster(db, rs.class_id, rs.term),
            )
            db.commit()
            db.refresh(rs)
        reports = sorted(
            rs.reports,
            key=lambda r: (
                r.student.last_name.lower(),
                r.student.first_name.lower(),
                r.student.student_number,
            ),
        )
        ctx = card_pdf_ctx(db, company_id=company_id, rs=rs, reports=reports)
        ctx["filename"] = _slug(f"report-cards-{rs.school_class.name}-{rs.term.name}")
        return ctx

    ctx = await asyncio.to_thread(_ctx)
    pdf = await asyncio.to_thread(render_pdf, "exams/report_card.html", ctx)
    return pdf_response(pdf, f"{ctx['filename']}.pdf", inline=inline)


@router.get("/report-sets/{set_id}/reports/{report_id}/pdf", dependencies=[can_read])
async def student_report_pdf(
    db: DbSession,
    company_id: CurrentCompany,
    set_id: UUID,
    report_id: UUID,
    inline: bool = Query(default=True),
):
    def _ctx():
        rs = report_services.get_set(db, set_id, company_id=company_id)
        report = (
            db.query(ExmStudentReport)
            .filter(
                ExmStudentReport.id == report_id,
                ExmStudentReport.report_set_id == rs.id,
            )
            .first()
        )
        if report is None:
            from fastapi import HTTPException

            raise HTTPException(status_code=404, detail="Report not found.")
        ctx = card_pdf_ctx(db, company_id=company_id, rs=rs, reports=[report])
        if not ctx["cards"]:
            raise conflict(
                f"{report.student.full_name} is no longer in {rs.school_class.name}, "
                "so there is no report card."
            )
        ctx["filename"] = _slug(
            f"report-card-{report.student.full_name}-{rs.term.name}"
        )
        return ctx

    ctx = await asyncio.to_thread(_ctx)
    pdf = await asyncio.to_thread(render_pdf, "exams/report_card.html", ctx)
    return pdf_response(pdf, f"{ctx['filename']}.pdf", inline=inline)


# ── Working with no connection ────────────────────────────────────────────────


@router.get("/offline/bundle", response_model=ExamsBundle, dependencies=[can_read])
def offline_bundle(
    db: DbSession, company_id: CurrentCompany, caller: CallerDep, scope: Scope = "mine"
):
    """This term's score sheets for the class subjects the caller may enter
    scores on."""
    return exams_bundle(db, company_id=company_id, caller=caller, scope=scope)


# ── Exam timetables (Phase 12) ────────────────────────────────────────────────

from .timetable_controllers import router as timetable_router  # noqa: E402

router.include_router(timetable_router)
