"""Student import from CSV or XLSX: download the template, upload, preview
each row as create or error, confirm.

One row is one student. Optional columns put the student in a class of the
current academic year (by class name) and give them a guardian: a guardian
already in Contacts with the same name and phone is reused, and siblings in
the same file who name the same guardian share one contact. Rows with errors
are skipped; the others are imported. Nothing is half-imported: the check
and the import run the same evaluation, and the import is one transaction.
"""

from __future__ import annotations

import csv
import io
from datetime import date, datetime
from uuid import UUID

from fastapi import HTTPException, UploadFile
from pydantic import BaseModel, ValidationError
from sqlalchemy import func
from sqlalchemy.orm import Session

from api.v1.company.models import Company
from api.v1.partners.models import Partner, PartnerType
from core.db import safe_commit
from core.validators import company_today

from .models import (
    EnrollmentStatus,
    GuardianRelationship,
    SchClass,
    SchEnrollment,
    SchGuardianLink,
    SchStudent,
    StudentStatus,
)
from .schemas import StudentBase
from .services.common import current_year
from .services.students import draw_student_number

COLUMNS = [
    "student_number",
    "first_name",
    "middle_name",
    "last_name",
    "gender",
    "date_of_birth",
    "admission_date",
    "class",
    "phone",
    "email",
    "address",
    "city",
    "previous_school",
    "medical_notes",
    "guardian_name",
    "guardian_relationship",
    "guardian_phone",
    "guardian_email",
]

MAX_BYTES = 5 * 1024 * 1024
MAX_ROWS = 5000


class RowOutcome(BaseModel):
    row_number: int
    action: str  # "create" | "error"
    label: str = ""
    errors: list[str] = []


class ImportOutcome(BaseModel):
    total_rows: int
    created: int
    error_count: int
    rows: list[RowOutcome]


def template_workbook() -> bytes:
    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Students"
    sheet.append(COLUMNS)
    sheet.append(
        [
            "",
            "Ama",
            "",
            "Mensah",
            "female",
            "2015-03-14",
            "2021-09-06",
            "Primary 4A",
            "",
            "",
            "12 Palm Street",
            "Accra",
            "",
            "Asthma: inhaler in bag",
            "Kofi Mensah",
            "father",
            "+233 24 000 0000",
            "",
        ]
    )
    buf = io.BytesIO()
    workbook.save(buf)
    return buf.getvalue()


def _read_rows(content: bytes, filename: str) -> list[dict]:
    if filename.lower().endswith(".csv"):
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise HTTPException(422, "The CSV file must be saved as UTF-8.") from exc
        return [dict(row) for row in csv.DictReader(io.StringIO(text))]
    if not filename.lower().endswith(".xlsx"):
        raise HTTPException(422, "Upload a .csv or .xlsx file.")

    from openpyxl import load_workbook

    try:
        workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception as exc:  # openpyxl raises several unrelated types
        raise HTTPException(
            422, "That file couldn't be read as an Excel workbook."
        ) from exc
    sheet = workbook.active
    rows_iter = sheet.iter_rows(values_only=True)
    try:
        headers = [str(h).strip() if h is not None else "" for h in next(rows_iter)]
    except StopIteration:
        return []
    rows = []
    for values in rows_iter:
        if all(v is None or (isinstance(v, str) and not v.strip()) for v in values):
            continue
        rows.append(
            {headers[i]: values[i] for i in range(len(headers)) if i < len(values)}
        )
    return rows


def _text(row: dict, key: str) -> str | None:
    value = row.get(key)
    if value is None:
        return None
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = str(value).strip()
    return text or None


def _date(row: dict, key: str, label: str, errors: list[str]) -> date | None:
    value = row.get(key)
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    errors.append(f"{label} '{text}' is not a date (use YYYY-MM-DD).")
    return None


_GENDERS = {"male": "male", "m": "male", "female": "female", "f": "female"}
_RELATIONSHIPS = {r.value: r for r in GuardianRelationship}


class _Context:
    def __init__(self, db: Session, company_id: UUID):
        self.db = db
        self.company_id = company_id
        self.today = company_today(db, company_id)
        self.year = current_year(db, company_id)
        self.classes: dict[str, SchClass] = {}
        self.class_counts: dict[UUID, int] = {}
        if self.year is not None:
            for cls in db.query(SchClass).filter(
                SchClass.company_id == company_id,
                SchClass.academic_year_id == self.year.id,
            ):
                self.classes[cls.name.casefold()] = cls
            self.class_counts = dict(
                db.query(SchEnrollment.class_id, func.count(SchEnrollment.id))
                .filter(
                    SchEnrollment.academic_year_id == self.year.id,
                    SchEnrollment.status == EnrollmentStatus.active,
                )
                .group_by(SchEnrollment.class_id)
                .all()
            )
        self.numbers = {
            n.upper()
            for (n,) in db.query(SchStudent.student_number).filter(
                SchStudent.company_id == company_id
            )
        }


def _evaluate(db: Session, file_rows: list[dict], *, company_id: UUID):
    if len(file_rows) > MAX_ROWS:
        raise HTTPException(
            422,
            f"The file has {len(file_rows)} rows; import at most {MAX_ROWS} at a time.",
        )
    if file_rows:
        missing = [c for c in ("first_name", "last_name") if c not in file_rows[0]]
        if missing:
            raise HTTPException(
                422,
                "The file is missing the column(s) "
                + ", ".join(missing)
                + ". Download the template for the expected headings.",
            )

    ctx = _Context(db, company_id)
    seen_numbers: set[str] = set()
    outcomes: list[RowOutcome] = []
    to_create: list[dict] = []

    for i, row in enumerate(file_rows, start=2):  # row 1 is the heading
        errors: list[str] = []
        first = _text(row, "first_name")
        last = _text(row, "last_name")
        label = " ".join(p for p in (first, last) if p) or f"Row {i}"

        gender_raw = (_text(row, "gender") or "").lower()
        gender = _GENDERS.get(gender_raw) if gender_raw else None
        if gender_raw and gender is None:
            errors.append(f"Gender '{gender_raw}' must be male or female.")

        dob = _date(row, "date_of_birth", "Date of birth", errors)
        admitted = _date(row, "admission_date", "Admission date", errors)
        if dob and dob > ctx.today:
            errors.append("Date of birth can't be in the future.")

        data = None
        try:
            data = StudentBase(
                student_number=_text(row, "student_number"),
                first_name=first or "",
                middle_name=_text(row, "middle_name"),
                last_name=last or "",
                gender=gender,
                date_of_birth=dob,
                admission_date=admitted,
                email=_text(row, "email"),
                phone=_text(row, "phone"),
                address=_text(row, "address"),
                city=_text(row, "city"),
                previous_school=_text(row, "previous_school"),
                medical_notes=_text(row, "medical_notes"),
            )
        except ValidationError as exc:
            for err in exc.errors():
                field = ".".join(str(p) for p in err["loc"]) or "row"
                message = str(err["msg"]).removeprefix("Value error, ")
                errors.append(f"{field.replace('_', ' ').capitalize()}: {message}")

        number = data.student_number if data else None
        if number:
            key = number.upper()
            if key in ctx.numbers:
                errors.append(f"Student number {number} already exists.")
            elif key in seen_numbers:
                errors.append(f"Student number {number} appears twice in the file.")
            seen_numbers.add(key)

        cls = None
        class_name = _text(row, "class")
        if class_name:
            if ctx.year is None:
                errors.append("A class was given but no academic year is current.")
            else:
                cls = ctx.classes.get(class_name.casefold())
                if cls is None:
                    errors.append(f"No class named '{class_name}' in {ctx.year.name}.")
                elif (
                    cls.capacity is not None
                    and ctx.class_counts.get(cls.id, 0) >= cls.capacity
                ):
                    errors.append(f"{cls.name} is full ({cls.capacity} places).")

        guardian = None
        guardian_name = _text(row, "guardian_name")
        relationship_raw = (_text(row, "guardian_relationship") or "guardian").lower()
        relationship = _RELATIONSHIPS.get(relationship_raw)
        if guardian_name:
            if relationship is None:
                errors.append(
                    f"Guardian relationship '{relationship_raw}' must be one of "
                    + ", ".join(_RELATIONSHIPS)
                    + "."
                )
            guardian = {
                "name": " ".join(guardian_name.split())[:255],
                "phone": (_text(row, "guardian_phone") or "")[:32] or None,
                "email": _text(row, "guardian_email"),
                "relationship": relationship or GuardianRelationship.guardian,
            }
        elif _text(row, "guardian_phone") or _text(row, "guardian_email"):
            errors.append(
                "Guardian name is required when a guardian phone or email is given."
            )

        if errors or data is None:
            outcomes.append(
                RowOutcome(row_number=i, action="error", label=label, errors=errors)
            )
            continue
        if cls is not None:
            ctx.class_counts[cls.id] = ctx.class_counts.get(cls.id, 0) + 1
        outcomes.append(RowOutcome(row_number=i, action="create", label=label))
        to_create.append({"data": data, "class": cls, "guardian": guardian})

    return (
        ImportOutcome(
            total_rows=len(file_rows),
            created=len(to_create),
            error_count=sum(1 for o in outcomes if o.action == "error"),
            rows=outcomes,
        ),
        to_create,
        ctx,
    )


async def _load_rows(file: UploadFile) -> list[dict]:
    content = await file.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise HTTPException(
            413, "The file is larger than 5 MB. Split it and import the parts."
        )
    return _read_rows(content, file.filename or "")


async def check_file(
    db: Session, file: UploadFile, *, company_id: UUID
) -> ImportOutcome:
    rows = await _load_rows(file)
    outcome, _, _ = _evaluate(db, rows, company_id=company_id)
    return outcome


def _find_or_make_guardian(
    db: Session, company_id: UUID, g: dict, cache: dict, currency: str
):
    key = (g["name"].casefold(), (g["phone"] or "").replace(" ", ""))
    if key in cache:
        return cache[key]
    q = db.query(Partner).filter(
        Partner.company_id == company_id, func.lower(Partner.name) == g["name"].lower()
    )
    partner = None
    for candidate in q.all():
        phones = {
            (candidate.phone or "").replace(" ", ""),
            (candidate.mobile or "").replace(" ", ""),
        }
        if key[1] and key[1] in phones or (not key[1] and not any(phones)):
            partner = candidate
            break
    if partner is None:
        partner = Partner(
            company_id=company_id,
            partner_type=PartnerType.individual,
            name=g["name"],
            phone=g["phone"],
            email=g["email"],
            is_customer=True,
            currency=currency,
        )
        db.add(partner)
        db.flush()
    cache[key] = partner
    return partner


async def import_file(
    db: Session, file: UploadFile, *, company_id: UUID, actor_id: UUID | None
) -> ImportOutcome:
    from api.v1.chatter.models import Message, MessageType

    rows = await _load_rows(file)
    outcome, to_create, ctx = _evaluate(db, rows, company_id=company_id)
    currency = (
        db.query(Company.default_currency).filter(Company.id == company_id).scalar()
        or "USD"
    )
    from .tenant_hooks import check_students

    check_students(db, company_id, adding=len(to_create))
    guardians: dict = {}
    typed = frozenset(
        item["data"].student_number.upper()
        for item in to_create
        if item["data"].student_number
    )

    for item in to_create:
        data: StudentBase = item["data"]
        number = data.student_number or draw_student_number(
            db, company_id, reserved=typed
        )
        admitted = data.admission_date or ctx.today
        student = SchStudent(
            company_id=company_id,
            student_number=number,
            status=StudentStatus.active,
            **data.model_dump(exclude={"student_number", "admission_date"}),
            admission_date=admitted,
        )
        db.add(student)
        db.flush()
        body = f"Student imported. Student number {number}."
        cls: SchClass | None = item["class"]
        if cls is not None:
            enrolled_on = min(
                max(admitted, cls.academic_year.start_date), cls.academic_year.end_date
            )
            db.add(
                SchEnrollment(
                    company_id=company_id,
                    class_id=cls.id,
                    student_id=student.id,
                    academic_year_id=cls.academic_year_id,
                    status=EnrollmentStatus.active,
                    enrolled_on=enrolled_on,
                )
            )
            body += f"\nEnrolled in {cls.name} ({cls.academic_year.name})."
        g = item["guardian"]
        if g is not None:
            partner = _find_or_make_guardian(db, company_id, g, guardians, currency)
            db.add(
                SchGuardianLink(
                    company_id=company_id,
                    student_id=student.id,
                    partner_id=partner.id,
                    relationship_type=g["relationship"],
                    is_primary=True,
                    is_emergency_contact=True,
                )
            )
            body += f"\nGuardian: {partner.name}."
        # Written directly rather than through post_message, which commits
        # and notifies per row: an import is one transaction and nobody
        # follows a student who did not exist a moment ago.
        db.add(
            Message(
                res_model=SchStudent.__chatter_model__,
                res_id=student.id,
                author_id=actor_id,
                message_type=MessageType.note,
                body=body,
                is_internal=True,
                is_system=True,
                company_id=company_id,
            )
        )
    safe_commit(db)
    return outcome
