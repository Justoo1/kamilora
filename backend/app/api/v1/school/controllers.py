"""School API, mounted at /api/v1/school.

Static paths (``/students/options``, ``/students/import``) are declared
before the ``/{id}`` routes they share a prefix with: a UUID path parameter
would otherwise answer them with a 422.
"""

from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile
from fastapi_pagination import Page
from fastapi_pagination.ext.sqlalchemy import paginate as paginate_query
from starlette import status

from api.v1.auth.dependencies import CurrentUser, require_permission
from core.dependencies import CurrentCompany, DbSession
from core.report_engine import pdf_response

from . import (
    bulk_import,
    website_sources,  # noqa: F401  (registers School's content for the public site)
)
from .models import StudentStatus
from .schemas import (
    AcademicYearCreate,
    AcademicYearResponse,
    AcademicYearUpdate,
    AcceptResult,
    BulkDeleteResult,
    BulkIds,
    ClassCreate,
    ClassElective,
    ClassListItem,
    ClassOption,
    ClassPromotion,
    ClassResponse,
    ClassStudentItem,
    ClassSubjectIn,
    ClassUpdate,
    ClosureCreate,
    ClosureResponse,
    ClosureUpdate,
    ClosureWhen,
    ElectiveStudentsIn,
    EmployeeOption,
    EnrollmentCreate,
    EnrollmentEnd,
    EnrollmentMove,
    EnrollmentResult,
    GenerateCheck,
    GenerateOptions,
    GenerateRunId,
    GradeLevelCreate,
    GradeLevelResponse,
    GradeLevelUpdate,
    GuardianLinkCreate,
    GuardianLinkUpdate,
    GuardianListItem,
    GuardianSummary,
    PeriodCreate,
    PeriodPopulate,
    PeriodPresetsResponse,
    PeriodResponse,
    PeriodUpdate,
    PhotoMatch,
    PhotoMatchRequest,
    PresetCatalog,
    PresetPopulate,
    PresetPopulateResult,
    ProgrammeCreate,
    ProgrammeResponse,
    ProgrammeUpdate,
    PromotionResult,
    Ref,
    RoomCreate,
    RoomResponse,
    RoomsAdded,
    RoomUpdate,
    SchoolDashboard,
    SchoolProfile,
    StudentCreate,
    StudentElectives,
    StudentElectivesIn,
    StudentListItem,
    StudentOption,
    StudentResponse,
    StudentUpdate,
    SubjectCreate,
    SubjectResponse,
    SubjectUpdate,
    TeacherCreate,
    TeacherResponse,
    TeacherTimesIn,
    TeacherTimesResponse,
    TeacherUpdate,
    TimetableCopy,
    TimetableCopyResult,
    TimetablePublishResult,
    TimetableResponse,
    TimetableRunResponse,
    TimetableSlotIn,
    YearEndClassesPreview,
    YearEndClassesResult,
    YearEndClassesRun,
    YearEndPromotionPreview,
    YearEndPromotionRun,
    YearEndTimetablePreview,
    YearEndTimetableResult,
    YearEndTimetableRun,
)
from .services import classes as class_services
from .services import closures as closure_services
from .services import curriculum, setup_presets
from .services import electives as elective_services
from .services import enrollments as enrollment_services
from .services import guardians as guardian_services
from .services import id_cards as id_card_services
from .services import periods as period_services
from .services import photos as photo_services
from .services import profile as profile_services
from .services import rooms as room_services
from .services import students as student_services
from .services import teachers as teacher_services
from .services import timetable as timetable_services
from .services import timetable_generate as generate_services
from .services import year_end as year_end_services
from .services import years as year_services
from .services.offline import SchoolBundle, school_bundle
from .services.offline import Scope as OfflineScope

router = APIRouter()

can_read = Depends(require_permission("school", ["read"]))
can_create = Depends(require_permission("school", ["create"]))
can_update = Depends(require_permission("school", ["update"]))
can_delete = Depends(require_permission("school", ["delete"]))
can_configure = Depends(require_permission("school", ["configure"]))

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
NO_CONTENT = status.HTTP_204_NO_CONTENT


# ── Dashboard and profile ─────────────────────────────────────────────────────


@router.get("/dashboard", response_model=SchoolDashboard, dependencies=[can_read])
def dashboard(db: DbSession, company_id: CurrentCompany):
    return profile_services.dashboard(db, company_id=company_id)


@router.get("/profile", response_model=SchoolProfile, dependencies=[can_read])
def get_profile(db: DbSession, company_id: CurrentCompany):
    return profile_services.get_profile(db, company_id=company_id)


@router.put("/profile", response_model=SchoolProfile, dependencies=[can_configure])
def save_profile(db: DbSession, company_id: CurrentCompany, data: SchoolProfile):
    return profile_services.save_profile(db, data, company_id=company_id)


# ── Academic years and terms ──────────────────────────────────────────────────


@router.get(
    "/academic-years",
    response_model=list[AcademicYearResponse],
    dependencies=[can_read],
)
def list_years(db: DbSession, company_id: CurrentCompany):
    return year_services.list_years(db, company_id=company_id)


@router.post(
    "/academic-years",
    response_model=AcademicYearResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[can_configure],
)
def create_year(db: DbSession, company_id: CurrentCompany, data: AcademicYearCreate):
    return year_services.create_year(db, data, company_id=company_id)


@router.get(
    "/academic-years/{year_id}",
    response_model=AcademicYearResponse,
    dependencies=[can_read],
)
def get_year(db: DbSession, company_id: CurrentCompany, year_id: UUID):
    return year_services.get_year(db, year_id, company_id=company_id)


@router.patch(
    "/academic-years/{year_id}",
    response_model=AcademicYearResponse,
    dependencies=[can_configure],
)
def update_year(
    db: DbSession, company_id: CurrentCompany, year_id: UUID, data: AcademicYearUpdate
):
    return year_services.update_year(db, year_id, data, company_id=company_id)


@router.delete(
    "/academic-years/{year_id}", status_code=NO_CONTENT, dependencies=[can_configure]
)
def delete_year(db: DbSession, company_id: CurrentCompany, year_id: UUID):
    year_services.delete_year(db, year_id, company_id=company_id)
    return Response(status_code=NO_CONTENT)


@router.post(
    "/academic-years/{year_id}/set-current",
    response_model=AcademicYearResponse,
    dependencies=[can_configure],
)
def set_current_year(db: DbSession, company_id: CurrentCompany, year_id: UUID):
    return year_services.set_current_year(db, year_id, company_id=company_id)


@router.post(
    "/terms/{term_id}/set-current",
    response_model=AcademicYearResponse,
    dependencies=[can_configure],
)
def set_current_term(db: DbSession, company_id: CurrentCompany, term_id: UUID):
    return year_services.set_current_term(db, term_id, company_id=company_id)


# ── Grade levels ──────────────────────────────────────────────────────────────


@router.get(
    "/grade-levels", response_model=list[GradeLevelResponse], dependencies=[can_read]
)
def list_grade_levels(
    db: DbSession, company_id: CurrentCompany, include_inactive: bool = True
):
    return curriculum.list_grade_levels(
        db, company_id=company_id, include_inactive=include_inactive
    )


@router.post(
    "/grade-levels",
    response_model=GradeLevelResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[can_configure],
)
def create_grade_level(
    db: DbSession, company_id: CurrentCompany, data: GradeLevelCreate
):
    return curriculum.create_grade_level(db, data, company_id=company_id)


@router.get(
    "/grade-levels/presets", response_model=PresetCatalog, dependencies=[can_configure]
)
def grade_level_presets(db: DbSession, company_id: CurrentCompany):
    return setup_presets.grade_level_presets(db, company_id=company_id)


@router.post(
    "/grade-levels/populate",
    response_model=PresetPopulateResult,
    dependencies=[can_configure],
)
def populate_grade_levels(
    db: DbSession, company_id: CurrentCompany, data: PresetPopulate
):
    return setup_presets.populate_grade_levels(db, data, company_id=company_id)


@router.patch(
    "/grade-levels/{level_id}",
    response_model=GradeLevelResponse,
    dependencies=[can_configure],
)
def update_grade_level(
    db: DbSession, company_id: CurrentCompany, level_id: UUID, data: GradeLevelUpdate
):
    return curriculum.update_grade_level(db, level_id, data, company_id=company_id)


@router.delete(
    "/grade-levels/{level_id}", status_code=NO_CONTENT, dependencies=[can_configure]
)
def delete_grade_level(db: DbSession, company_id: CurrentCompany, level_id: UUID):
    curriculum.delete_grade_level(db, level_id, company_id=company_id)
    return Response(status_code=NO_CONTENT)


# ── Periods ───────────────────────────────────────────────────────────────────


@router.get("/periods", response_model=list[PeriodResponse], dependencies=[can_read])
def list_periods(db: DbSession, company_id: CurrentCompany):
    return period_services.list_periods(db, company_id=company_id)


@router.get(
    "/periods/presets",
    response_model=PeriodPresetsResponse,
    dependencies=[can_configure],
)
def period_presets(db: DbSession, company_id: CurrentCompany):
    return period_services.period_presets_for(db, company_id=company_id)


@router.post(
    "/periods/populate",
    response_model=list[PeriodResponse],
    dependencies=[can_configure],
)
def populate_periods(db: DbSession, company_id: CurrentCompany, data: PeriodPopulate):
    return period_services.populate_periods(db, data, company_id=company_id)


@router.post(
    "/periods",
    response_model=PeriodResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[can_configure],
)
def create_period(db: DbSession, company_id: CurrentCompany, data: PeriodCreate):
    return period_services.create_period(db, data, company_id=company_id)


@router.patch(
    "/periods/{period_id}",
    response_model=PeriodResponse,
    dependencies=[can_configure],
)
def update_period(
    db: DbSession, company_id: CurrentCompany, period_id: UUID, data: PeriodUpdate
):
    return period_services.update_period(db, period_id, data, company_id=company_id)


@router.delete(
    "/periods/{period_id}", status_code=NO_CONTENT, dependencies=[can_configure]
)
def delete_period(db: DbSession, company_id: CurrentCompany, period_id: UUID):
    period_services.delete_period(db, period_id, company_id=company_id)
    return Response(status_code=NO_CONTENT)


# ── Closures ──────────────────────────────────────────────────────────────────


@router.get("/closures", response_model=Page[ClosureResponse], dependencies=[can_read])
def list_closures(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(None, max_length=200),
    when: ClosureWhen = "all",
    date_from: date | None = None,
    date_to: date | None = None,
    sort: str | None = None,
):
    query = closure_services.closures_query(
        db,
        company_id=company_id,
        q=q,
        when=when,
        date_from=date_from,
        date_to=date_to,
        sort=sort,
    )
    return paginate_query(
        db,
        query,
        transformer=lambda rows: closure_services.decorate(db, company_id, rows),
    )


@router.post(
    "/closures",
    response_model=ClosureResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[can_configure],
)
def create_closure(db: DbSession, company_id: CurrentCompany, data: ClosureCreate):
    return closure_services.create_closure(db, data, company_id=company_id)


@router.post(
    "/closures/bulk-delete",
    response_model=BulkDeleteResult,
    dependencies=[can_configure],
)
def bulk_delete_closures(db: DbSession, company_id: CurrentCompany, data: BulkIds):
    return closure_services.bulk_delete_closures(db, data.ids, company_id=company_id)


@router.get(
    "/closures/presets", response_model=PresetCatalog, dependencies=[can_configure]
)
def closure_presets(
    db: DbSession, company_id: CurrentCompany, academic_year_id: UUID | None = None
):
    return setup_presets.closure_presets(
        db, company_id=company_id, academic_year_id=academic_year_id
    )


@router.post(
    "/closures/populate",
    response_model=PresetPopulateResult,
    dependencies=[can_configure],
)
def populate_closures(db: DbSession, company_id: CurrentCompany, data: PresetPopulate):
    return setup_presets.populate_closures(db, data, company_id=company_id)


@router.get(
    "/closures/{closure_id}", response_model=ClosureResponse, dependencies=[can_read]
)
def get_closure(db: DbSession, company_id: CurrentCompany, closure_id: UUID):
    return closure_services.get_closure(db, closure_id, company_id=company_id)


@router.patch(
    "/closures/{closure_id}",
    response_model=ClosureResponse,
    dependencies=[can_configure],
)
def update_closure(
    db: DbSession, company_id: CurrentCompany, closure_id: UUID, data: ClosureUpdate
):
    return closure_services.update_closure(db, closure_id, data, company_id=company_id)


@router.delete(
    "/closures/{closure_id}", status_code=NO_CONTENT, dependencies=[can_configure]
)
def delete_closure(db: DbSession, company_id: CurrentCompany, closure_id: UUID):
    closure_services.delete_closure(db, closure_id, company_id=company_id)
    return Response(status_code=NO_CONTENT)


# ── Subjects ──────────────────────────────────────────────────────────────────


@router.get("/subjects", response_model=Page[SubjectResponse], dependencies=[can_read])
def list_subjects(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(None, max_length=200),
    is_active: bool | None = None,
    is_core: bool | None = None,
    programme_id: UUID | None = None,
    sort: str | None = None,
):
    query = curriculum.subjects_query(
        db,
        company_id=company_id,
        q=q,
        is_active=is_active,
        is_core=is_core,
        programme_id=programme_id,
        sort=sort,
    )
    return paginate_query(
        db,
        query,
        transformer=lambda rows: curriculum.decorate_subjects(db, company_id, rows),
    )


@router.post(
    "/subjects",
    response_model=SubjectResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[can_configure],
)
def create_subject(db: DbSession, company_id: CurrentCompany, data: SubjectCreate):
    return curriculum.create_subject(db, data, company_id=company_id)


@router.post(
    "/subjects/bulk-delete",
    response_model=BulkDeleteResult,
    dependencies=[can_configure],
)
def bulk_delete_subjects(db: DbSession, company_id: CurrentCompany, data: BulkIds):
    return curriculum.bulk_delete_subjects(db, data.ids, company_id=company_id)


@router.get(
    "/subjects/{subject_id}", response_model=SubjectResponse, dependencies=[can_read]
)
def get_subject(db: DbSession, company_id: CurrentCompany, subject_id: UUID):
    return curriculum.get_subject(db, subject_id, company_id=company_id)


@router.patch(
    "/subjects/{subject_id}",
    response_model=SubjectResponse,
    dependencies=[can_configure],
)
def update_subject(
    db: DbSession, company_id: CurrentCompany, subject_id: UUID, data: SubjectUpdate
):
    return curriculum.update_subject(db, subject_id, data, company_id=company_id)


@router.delete(
    "/subjects/{subject_id}", status_code=NO_CONTENT, dependencies=[can_configure]
)
def delete_subject(db: DbSession, company_id: CurrentCompany, subject_id: UUID):
    curriculum.delete_subject(db, subject_id, company_id=company_id)
    return Response(status_code=NO_CONTENT)


# ── Programmes ────────────────────────────────────────────────────────────────


@router.get(
    "/programmes", response_model=list[ProgrammeResponse], dependencies=[can_read]
)
def list_programmes(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(None, max_length=200),
):
    return curriculum.list_programmes(db, company_id=company_id, q=q)


@router.post(
    "/programmes",
    response_model=ProgrammeResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[can_configure],
)
def create_programme(db: DbSession, company_id: CurrentCompany, data: ProgrammeCreate):
    return curriculum.create_programme(db, data, company_id=company_id)


@router.get(
    "/programmes/presets", response_model=PresetCatalog, dependencies=[can_configure]
)
def programme_presets(db: DbSession, company_id: CurrentCompany):
    return setup_presets.programme_presets(db, company_id=company_id)


@router.post(
    "/programmes/populate",
    response_model=PresetPopulateResult,
    dependencies=[can_configure],
)
def populate_programmes(
    db: DbSession, company_id: CurrentCompany, data: PresetPopulate
):
    return setup_presets.populate_programmes(db, data, company_id=company_id)


@router.get(
    "/programmes/{programme_id}",
    response_model=ProgrammeResponse,
    dependencies=[can_read],
)
def get_programme(db: DbSession, company_id: CurrentCompany, programme_id: UUID):
    return curriculum.get_programme(db, programme_id, company_id=company_id)


@router.patch(
    "/programmes/{programme_id}",
    response_model=ProgrammeResponse,
    dependencies=[can_configure],
)
def update_programme(
    db: DbSession, company_id: CurrentCompany, programme_id: UUID, data: ProgrammeUpdate
):
    return curriculum.update_programme(db, programme_id, data, company_id=company_id)


@router.delete(
    "/programmes/{programme_id}", status_code=NO_CONTENT, dependencies=[can_configure]
)
def delete_programme(db: DbSession, company_id: CurrentCompany, programme_id: UUID):
    curriculum.delete_programme(db, programme_id, company_id=company_id)
    return Response(status_code=NO_CONTENT)


# ── Teachers ──────────────────────────────────────────────────────────────────


@router.get("/teachers", response_model=Page[TeacherResponse], dependencies=[can_read])
def list_teachers(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(None, max_length=200),
    is_active: bool | None = None,
    sort: str | None = None,
):
    query = teacher_services.teachers_query(
        db, company_id=company_id, q=q, is_active=is_active, sort=sort
    )
    return paginate_query(
        db,
        query,
        transformer=lambda rows: teacher_services.decorate(db, company_id, rows),
    )


@router.get("/teachers/options", response_model=list[Ref], dependencies=[can_read])
def teacher_options(db: DbSession, company_id: CurrentCompany):
    return teacher_services.teacher_options(db, company_id=company_id)


@router.get(
    "/teachers/employee-options",
    response_model=list[EmployeeOption],
    dependencies=[can_configure],
)
def employee_options(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(None, max_length=200),
    limit: int = Query(20, ge=1, le=100),
):
    return teacher_services.employee_options(
        db, company_id=company_id, q=q, limit=limit
    )


@router.post(
    "/teachers",
    response_model=TeacherResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[can_configure],
)
def create_teacher(db: DbSession, company_id: CurrentCompany, data: TeacherCreate):
    return teacher_services.create_teacher(db, data, company_id=company_id)


@router.post(
    "/teachers/bulk-delete",
    response_model=BulkDeleteResult,
    dependencies=[can_configure],
)
def bulk_delete_teachers(db: DbSession, company_id: CurrentCompany, data: BulkIds):
    return teacher_services.bulk_delete_teachers(db, data.ids, company_id=company_id)


@router.get(
    "/teachers/{teacher_id}", response_model=TeacherResponse, dependencies=[can_read]
)
def get_teacher(db: DbSession, company_id: CurrentCompany, teacher_id: UUID):
    return teacher_services.get_teacher(db, teacher_id, company_id=company_id)


@router.patch(
    "/teachers/{teacher_id}",
    response_model=TeacherResponse,
    dependencies=[can_configure],
)
def update_teacher(
    db: DbSession, company_id: CurrentCompany, teacher_id: UUID, data: TeacherUpdate
):
    return teacher_services.update_teacher(db, teacher_id, data, company_id=company_id)


@router.get(
    "/teachers/{teacher_id}/times",
    response_model=TeacherTimesResponse,
    dependencies=[can_read],
)
def get_teacher_times(db: DbSession, company_id: CurrentCompany, teacher_id: UUID):
    return teacher_services.teacher_times(db, teacher_id, company_id=company_id)


@router.put(
    "/teachers/{teacher_id}/times",
    response_model=TeacherTimesResponse,
    dependencies=[can_update],
)
def set_teacher_times(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    teacher_id: UUID,
    data: TeacherTimesIn,
):
    return teacher_services.set_teacher_times(
        db, teacher_id, data, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.delete(
    "/teachers/{teacher_id}", status_code=NO_CONTENT, dependencies=[can_configure]
)
def delete_teacher(db: DbSession, company_id: CurrentCompany, teacher_id: UUID):
    teacher_services.delete_teacher(db, teacher_id, company_id=company_id)
    return Response(status_code=NO_CONTENT)


# ── Students ──────────────────────────────────────────────────────────────────


@router.get("/students", response_model=Page[StudentListItem], dependencies=[can_read])
def list_students(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(None, max_length=200),
    status: StudentStatus | None = None,
    gender: Literal["male", "female"] | None = None,
    class_id: UUID | None = None,
    grade_level_id: UUID | None = None,
    without_class: bool = False,
    sort: str | None = None,
):
    query = student_services.students_query(
        db,
        company_id=company_id,
        q=q,
        status=status,
        gender=gender,
        class_id=class_id,
        grade_level_id=grade_level_id,
        without_class=without_class,
        sort=sort,
    )
    return paginate_query(
        db,
        query,
        transformer=lambda rows: student_services.decorate(db, company_id, rows),
    )


@router.get(
    "/students/options", response_model=list[StudentOption], dependencies=[can_read]
)
def student_options(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(None, max_length=200),
    not_in_year_id: UUID | None = None,
    limit: int = Query(20, ge=1, le=100),
):
    return student_services.student_options(
        db, company_id=company_id, q=q, limit=limit, not_in_year_id=not_in_year_id
    )


@router.get("/students/import/template", dependencies=[can_create])
def student_import_template():
    return Response(
        content=bulk_import.template_workbook(),
        media_type=XLSX_MIME,
        headers={
            "Content-Disposition": 'attachment; filename="student-import-template.xlsx"'
        },
    )


@router.post(
    "/students/import/check",
    response_model=bulk_import.ImportOutcome,
    dependencies=[can_create],
)
async def check_student_import(
    db: DbSession, company_id: CurrentCompany, file: UploadFile = File(...)
):
    return await bulk_import.check_file(db, file, company_id=company_id)


@router.post(
    "/students/import",
    response_model=bulk_import.ImportOutcome,
    dependencies=[can_create],
)
async def import_students(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    file: UploadFile = File(...),
):
    return await bulk_import.import_file(
        db, file, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.post(
    "/students/photo-matches",
    response_model=list[PhotoMatch],
    dependencies=[can_update],
)
def student_photo_matches(
    db: DbSession, company_id: CurrentCompany, data: PhotoMatchRequest
):
    """Which student each picked file is for (its name is a student number)."""
    return photo_services.photo_matches(db, data.names, company_id=company_id)


@router.post(
    "/students/bulk-delete", response_model=BulkDeleteResult, dependencies=[can_delete]
)
def bulk_delete_students(db: DbSession, company_id: CurrentCompany, data: BulkIds):
    return student_services.bulk_delete_students(db, data.ids, company_id=company_id)


@router.post(
    "/students",
    response_model=StudentResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[can_create],
)
def create_student(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    data: StudentCreate,
):
    return student_services.create_student(
        db, data, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.get(
    "/students/{student_id}", response_model=StudentResponse, dependencies=[can_read]
)
def get_student(db: DbSession, company_id: CurrentCompany, student_id: UUID):
    return student_services.get_student(db, student_id, company_id=company_id)


@router.patch(
    "/students/{student_id}", response_model=StudentResponse, dependencies=[can_update]
)
def update_student(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    student_id: UUID,
    data: StudentUpdate,
):
    return student_services.update_student(
        db, student_id, data, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.delete(
    "/students/{student_id}", status_code=NO_CONTENT, dependencies=[can_delete]
)
def delete_student(db: DbSession, company_id: CurrentCompany, student_id: UUID):
    student_services.delete_student(db, student_id, company_id=company_id)
    return Response(status_code=NO_CONTENT)


@router.get("/students/{student_id}/photo", dependencies=[can_read])
def get_student_photo(
    db: DbSession,
    company_id: CurrentCompany,
    student_id: UUID,
    size: Literal["thumb", "full"] = "full",
):
    return photo_services.photo_response(db, student_id, size, company_id=company_id)


@router.put(
    "/students/{student_id}/photo",
    response_model=StudentResponse,
    dependencies=[can_update],
)
async def upload_student_photo(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    student_id: UUID,
    file: UploadFile = File(...),
):
    data = await file.read(photo_services.MAX_UPLOAD_BYTES + 1)
    photo_services.set_photo(
        db, student_id, data, company_id=company_id, actor_id=current_user.get_uuid()
    )
    return student_services.get_student(db, student_id, company_id=company_id)


@router.delete(
    "/students/{student_id}/photo",
    response_model=StudentResponse,
    dependencies=[can_update],
)
def delete_student_photo(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    student_id: UUID,
):
    photo_services.remove_photo(
        db, student_id, company_id=company_id, actor_id=current_user.get_uuid()
    )
    return student_services.get_student(db, student_id, company_id=company_id)


@router.get("/students/{student_id}/id-card", dependencies=[can_read])
def student_id_card(db: DbSession, company_id: CurrentCompany, student_id: UUID):
    pdf, name = id_card_services.student_card_pdf(db, student_id, company_id=company_id)
    return pdf_response(pdf, name)


# ── Guardians ─────────────────────────────────────────────────────────────────


@router.get(
    "/guardians", response_model=Page[GuardianListItem], dependencies=[can_read]
)
def list_guardians(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(None, max_length=200),
    sort: str | None = None,
):
    query = guardian_services.guardians_query(db, company_id=company_id, q=q, sort=sort)
    return paginate_query(
        db,
        query,
        transformer=lambda rows: guardian_services.decorate_guardians(db, rows),
    )


@router.post(
    "/students/{student_id}/guardians",
    response_model=list[GuardianSummary],
    status_code=status.HTTP_201_CREATED,
    dependencies=[can_update],
)
def add_guardian(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    student_id: UUID,
    data: GuardianLinkCreate,
):
    return guardian_services.add_guardian(
        db, student_id, data, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.patch(
    "/students/{student_id}/guardians/{link_id}",
    response_model=list[GuardianSummary],
    dependencies=[can_update],
)
def update_guardian(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    student_id: UUID,
    link_id: UUID,
    data: GuardianLinkUpdate,
):
    return guardian_services.update_guardian(
        db,
        student_id,
        link_id,
        data,
        company_id=company_id,
        actor_id=current_user.get_uuid(),
    )


@router.delete(
    "/students/{student_id}/guardians/{link_id}",
    response_model=list[GuardianSummary],
    dependencies=[can_update],
)
def remove_guardian(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    student_id: UUID,
    link_id: UUID,
):
    return guardian_services.remove_guardian(
        db, student_id, link_id, company_id=company_id, actor_id=current_user.get_uuid()
    )


# ── Classes ───────────────────────────────────────────────────────────────────


@router.get("/classes", response_model=Page[ClassListItem], dependencies=[can_read])
def list_classes(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(None, max_length=200),
    academic_year_id: UUID | None = None,
    grade_level_id: UUID | None = None,
    programme_id: UUID | None = None,
    class_teacher_id: UUID | None = None,
    sort: str | None = None,
):
    query = class_services.classes_query(
        db,
        company_id=company_id,
        q=q,
        academic_year_id=academic_year_id,
        grade_level_id=grade_level_id,
        programme_id=programme_id,
        class_teacher_id=class_teacher_id,
        sort=sort,
    )
    return paginate_query(
        db, query, transformer=lambda rows: class_services.decorate(db, rows)
    )


@router.get(
    "/classes/options", response_model=list[ClassOption], dependencies=[can_read]
)
def class_options(
    db: DbSession,
    company_id: CurrentCompany,
    academic_year_id: UUID | None = None,
    q: str | None = Query(None, max_length=200),
    limit: int = Query(50, ge=1, le=200),
):
    return class_services.class_options(
        db, company_id=company_id, academic_year_id=academic_year_id, q=q, limit=limit
    )


@router.post(
    "/classes",
    response_model=ClassResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[can_create],
)
def create_class(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    data: ClassCreate,
):
    return class_services.create_class(
        db, data, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.post(
    "/classes/one-per-level",
    response_model=PresetPopulateResult,
    dependencies=[can_create],
)
def one_class_per_level(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    academic_year_id: UUID = Query(...),
):
    return class_services.one_class_per_level(
        db, academic_year_id, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.post(
    "/classes/bulk-delete", response_model=BulkDeleteResult, dependencies=[can_delete]
)
def bulk_delete_classes(db: DbSession, company_id: CurrentCompany, data: BulkIds):
    return class_services.bulk_delete_classes(db, data.ids, company_id=company_id)


@router.get(
    "/classes/{class_id}", response_model=ClassResponse, dependencies=[can_read]
)
def get_class(db: DbSession, company_id: CurrentCompany, class_id: UUID):
    return class_services.get_class(db, class_id, company_id=company_id)


@router.patch(
    "/classes/{class_id}", response_model=ClassResponse, dependencies=[can_update]
)
def update_class(
    db: DbSession, company_id: CurrentCompany, class_id: UUID, data: ClassUpdate
):
    return class_services.update_class(db, class_id, data, company_id=company_id)


@router.delete("/classes/{class_id}", status_code=NO_CONTENT, dependencies=[can_delete])
def delete_class(db: DbSession, company_id: CurrentCompany, class_id: UUID):
    class_services.delete_class(db, class_id, company_id=company_id)
    return Response(status_code=NO_CONTENT)


@router.put(
    "/classes/{class_id}/subjects",
    response_model=ClassResponse,
    dependencies=[can_update],
)
def set_class_subjects(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    class_id: UUID,
    rows: list[ClassSubjectIn],
):
    return class_services.set_class_subjects(
        db, class_id, rows, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.get(
    "/classes/{class_id}/students",
    response_model=list[ClassStudentItem],
    dependencies=[can_read],
)
def class_students(
    db: DbSession,
    company_id: CurrentCompany,
    class_id: UUID,
    include_past: bool = False,
):
    return enrollment_services.class_students(
        db, class_id, company_id=company_id, include_past=include_past
    )


@router.get(
    "/classes/{class_id}/electives",
    response_model=list[ClassElective],
    dependencies=[can_read],
)
def class_electives(db: DbSession, company_id: CurrentCompany, class_id: UUID):
    return elective_services.class_electives(db, class_id, company_id=company_id)


@router.put(
    "/classes/{class_id}/electives/{class_subject_id}",
    response_model=list[ClassElective],
    dependencies=[can_update],
)
def set_class_elective(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    class_id: UUID,
    class_subject_id: UUID,
    data: ElectiveStudentsIn,
):
    return elective_services.set_class_elective(
        db,
        class_id,
        class_subject_id,
        data,
        company_id=company_id,
        actor_id=current_user.get_uuid(),
    )


@router.get(
    "/students/{student_id}/electives",
    response_model=StudentElectives,
    dependencies=[can_read],
)
def student_electives(db: DbSession, company_id: CurrentCompany, student_id: UUID):
    return elective_services.student_electives(db, student_id, company_id=company_id)


@router.put(
    "/students/{student_id}/electives",
    response_model=StudentElectives,
    dependencies=[can_update],
)
def set_student_electives(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    student_id: UUID,
    data: StudentElectivesIn,
):
    return elective_services.set_student_electives(
        db, student_id, data, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.post(
    "/classes/{class_id}/enrollments",
    response_model=EnrollmentResult,
    status_code=status.HTTP_201_CREATED,
    dependencies=[can_create],
)
def enroll_students(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    class_id: UUID,
    data: EnrollmentCreate,
):
    return enrollment_services.enroll_students(
        db, class_id, data, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.get("/classes/{class_id}/id-cards", dependencies=[can_read])
def class_id_cards(db: DbSession, company_id: CurrentCompany, class_id: UUID):
    pdf, name = id_card_services.class_cards_pdf(db, class_id, company_id=company_id)
    return pdf_response(pdf, name)


@router.post(
    "/classes/{class_id}/promote",
    response_model=PromotionResult,
    dependencies=[can_update],
)
def promote_class(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    class_id: UUID,
    data: ClassPromotion,
):
    return enrollment_services.promote(
        db, class_id, data, company_id=company_id, actor_id=current_user.get_uuid()
    )


# ── Enrollments ───────────────────────────────────────────────────────────────


@router.post(
    "/enrollments/{enrollment_id}/end",
    status_code=NO_CONTENT,
    dependencies=[can_update],
)
def end_enrollment(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    enrollment_id: UUID,
    data: EnrollmentEnd,
):
    enrollment_services.end_enrollment(
        db, enrollment_id, data, company_id=company_id, actor_id=current_user.get_uuid()
    )
    return Response(status_code=NO_CONTENT)


@router.post(
    "/enrollments/{enrollment_id}/move",
    status_code=NO_CONTENT,
    dependencies=[can_update],
)
def move_enrollment(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    enrollment_id: UUID,
    data: EnrollmentMove,
):
    enrollment_services.move_enrollment(
        db, enrollment_id, data, company_id=company_id, actor_id=current_user.get_uuid()
    )
    return Response(status_code=NO_CONTENT)


@router.delete(
    "/enrollments/{enrollment_id}", status_code=NO_CONTENT, dependencies=[can_delete]
)
def delete_enrollment(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    enrollment_id: UUID,
):
    enrollment_services.delete_enrollment(
        db, enrollment_id, company_id=company_id, actor_id=current_user.get_uuid()
    )
    return Response(status_code=NO_CONTENT)


# ── Timetable ─────────────────────────────────────────────────────────────────


@router.get(
    "/timetable/mine", response_model=TimetableResponse, dependencies=[can_read]
)
def my_timetable(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    term_id: UUID | None = None,
):
    return timetable_services.my_timetable(
        db, company_id=company_id, user_id=current_user.get_uuid(), term_id=term_id
    )


@router.get("/rooms", response_model=Page[RoomResponse], dependencies=[can_read])
def list_rooms(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(None, max_length=200),
    active: bool | None = None,
    sort: str | None = None,
):
    query = room_services.rooms_query(
        db, company_id=company_id, q=q, active=active, sort=sort
    )
    return paginate_query(
        db,
        query,
        transformer=lambda rows: room_services.decorate(db, company_id, rows),
    )


@router.post(
    "/rooms",
    response_model=RoomResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[can_configure],
)
def create_room(db: DbSession, company_id: CurrentCompany, data: RoomCreate):
    return room_services.create_room(db, data, company_id=company_id)


@router.post(
    "/rooms/bulk-delete", response_model=BulkDeleteResult, dependencies=[can_configure]
)
def bulk_delete_rooms(db: DbSession, company_id: CurrentCompany, data: BulkIds):
    return room_services.bulk_delete_rooms(db, data.ids, company_id=company_id)


@router.post(
    "/rooms/add-in-use", response_model=RoomsAdded, dependencies=[can_configure]
)
def add_rooms_in_use(db: DbSession, company_id: CurrentCompany):
    return room_services.add_rooms_in_use(db, company_id=company_id)


@router.get("/rooms/options", response_model=list[str], dependencies=[can_read])
def room_options(
    db: DbSession,
    company_id: CurrentCompany,
    q: str | None = Query(None, max_length=200),
    term_id: UUID | None = None,
    limit: int = Query(100, ge=1, le=500),
):
    return room_services.room_options(
        db, company_id=company_id, q=q, term_id=term_id, limit=limit
    )


@router.get("/rooms/{room_id}", response_model=RoomResponse, dependencies=[can_read])
def get_room(db: DbSession, company_id: CurrentCompany, room_id: UUID):
    room = room_services.get_room(db, room_id, company_id=company_id)
    return room_services.room_out(db, room)


@router.patch(
    "/rooms/{room_id}", response_model=RoomResponse, dependencies=[can_configure]
)
def update_room(
    db: DbSession, company_id: CurrentCompany, room_id: UUID, data: RoomUpdate
):
    return room_services.update_room(db, room_id, data, company_id=company_id)


@router.delete("/rooms/{room_id}", status_code=NO_CONTENT, dependencies=[can_configure])
def delete_room(db: DbSession, company_id: CurrentCompany, room_id: UUID):
    room_services.delete_room(db, room_id, company_id=company_id)
    return Response(status_code=NO_CONTENT)


@router.get("/timetable", response_model=TimetableResponse, dependencies=[can_read])
def get_timetable(
    db: DbSession,
    company_id: CurrentCompany,
    term_id: UUID,
    class_id: UUID | None = None,
    teacher_id: UUID | None = None,
    room: str | None = Query(None, max_length=64),
):
    return timetable_services.get_timetable(
        db,
        company_id=company_id,
        term_id=term_id,
        class_id=class_id,
        teacher_id=teacher_id,
        room=room,
    )


@router.put(
    "/classes/{class_id}/timetable",
    response_model=TimetableResponse,
    dependencies=[can_update],
)
def set_class_timetable(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    class_id: UUID,
    term_id: UUID,
    rows: list[TimetableSlotIn],
):
    return timetable_services.set_class_timetable(
        db,
        class_id,
        term_id,
        rows,
        company_id=company_id,
        actor_id=current_user.get_uuid(),
    )


@router.post(
    "/terms/{term_id}/timetable/copy",
    response_model=TimetableCopyResult,
    dependencies=[can_configure],
)
def copy_timetable(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    term_id: UUID,
    data: TimetableCopy,
):
    return timetable_services.copy_timetable(
        db, term_id, data, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.post(
    "/terms/{term_id}/timetable/publish",
    response_model=TimetablePublishResult,
    dependencies=[can_configure],
)
def publish_timetable(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    term_id: UUID,
):
    return timetable_services.publish_timetable(
        db, term_id, company_id=company_id, actor_id=current_user.get_uuid()
    )


# ── Generating a term's timetable ─────────────────────────────────────────────


@router.get(
    "/terms/{term_id}/timetable/generate/check",
    response_model=GenerateCheck,
    dependencies=[can_configure],
)
def check_generate(
    db: DbSession,
    company_id: CurrentCompany,
    term_id: UUID,
    class_ids: list[UUID] | None = Query(None, max_length=500),
    max_per_day: int = Query(2, ge=1, le=10),
):
    return generate_services.check(
        db, term_id, class_ids=class_ids, max_per_day=max_per_day, company_id=company_id
    )


@router.get(
    "/terms/{term_id}/timetable/generate/run",
    response_model=TimetableRunResponse | None,
    dependencies=[can_configure],
)
def get_generate_run(db: DbSession, company_id: CurrentCompany, term_id: UUID):
    return generate_services.get_run(db, term_id, company_id=company_id)


@router.post(
    "/terms/{term_id}/timetable/generate",
    response_model=TimetableRunResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[can_configure],
)
def start_generate(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    term_id: UUID,
    data: GenerateOptions,
):
    return generate_services.start(
        db, term_id, data, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.post(
    "/terms/{term_id}/timetable/generate/accept",
    response_model=AcceptResult,
    dependencies=[can_configure],
)
def accept_generate(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    term_id: UUID,
    data: GenerateRunId,
):
    return generate_services.accept(
        db,
        term_id,
        data.run_id,
        company_id=company_id,
        actor_id=current_user.get_uuid(),
    )


@router.delete(
    "/terms/{term_id}/timetable/generate/run",
    status_code=NO_CONTENT,
    dependencies=[can_configure],
)
def discard_generate(db: DbSession, company_id: CurrentCompany, term_id: UUID):
    generate_services.discard(db, term_id, company_id=company_id)
    return Response(status_code=NO_CONTENT)


# ── Working with no connection ────────────────────────────────────────────────


@router.get("/offline/bundle", response_model=SchoolBundle, dependencies=[can_read])
def offline_bundle(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    scope: OfflineScope = "mine",
):
    """What a device keeps to show students, classes and timetables, and to
    work out a class list, with no connection."""
    return school_bundle(
        db, company_id=company_id, user_id=current_user.get_uuid(), scope=scope
    )


# ── Year end ──────────────────────────────────────────────────────────────────


@router.get(
    "/year-end/classes",
    response_model=YearEndClassesPreview,
    dependencies=[can_configure],
)
def year_end_classes_preview(
    db: DbSession, company_id: CurrentCompany, from_year_id: UUID, to_year_id: UUID
):
    return year_end_services.classes_preview(
        db, from_year_id, to_year_id, company_id=company_id
    )


@router.post(
    "/year-end/classes",
    response_model=YearEndClassesResult,
    dependencies=[can_configure],
)
def year_end_copy_classes(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    data: YearEndClassesRun,
):
    return year_end_services.copy_classes(
        db, data, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.get(
    "/year-end/timetables",
    response_model=YearEndTimetablePreview,
    dependencies=[can_configure],
)
def year_end_timetables_preview(
    db: DbSession, company_id: CurrentCompany, from_year_id: UUID, to_year_id: UUID
):
    return year_end_services.timetables_preview(
        db, from_year_id, to_year_id, company_id=company_id
    )


@router.post(
    "/year-end/timetables",
    response_model=YearEndTimetableResult,
    dependencies=[can_configure],
)
def year_end_copy_timetables(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    data: YearEndTimetableRun,
):
    return year_end_services.copy_timetables(
        db, data, company_id=company_id, actor_id=current_user.get_uuid()
    )


@router.get(
    "/year-end/promotion",
    response_model=YearEndPromotionPreview,
    dependencies=[can_configure],
)
def year_end_promotion_preview(
    db: DbSession, company_id: CurrentCompany, from_year_id: UUID, to_year_id: UUID
):
    return year_end_services.promotion_preview(
        db, from_year_id, to_year_id, company_id=company_id
    )


@router.post(
    "/year-end/promotion",
    response_model=PromotionResult,
    dependencies=[can_configure],
)
def year_end_promote(
    db: DbSession,
    company_id: CurrentCompany,
    current_user: CurrentUser,
    data: YearEndPromotionRun,
):
    return year_end_services.promote_school(
        db, data, company_id=company_id, actor_id=current_user.get_uuid()
    )
