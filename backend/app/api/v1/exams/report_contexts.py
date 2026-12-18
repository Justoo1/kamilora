"""Context builders for Exams PDFs (``templates/reports/exams``): report
cards and the class broadsheet."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from api.v1.company.models import Company
from api.v1.school.models import SchSettings, SchStudent
from api.v1.school.services.photos import card_photo
from core.report_engine import fetch_logo_as_base64

from .models import ExmReportSet, ExmStudentReport, ReportStatus
from .schemas import Broadsheet
from .services.common import fmt_mark, get_settings_row, today
from .services.results import compute_class


def company_ctx(db: Session, company_id: UUID) -> dict:
    """Letterhead, scoped to the caller's company, with the school profile."""
    company = db.query(Company).filter(Company.id == company_id).first()
    profile = db.query(SchSettings).filter(SchSettings.company_id == company_id).first()
    if not company:
        base = {
            "name": "School",
            "address": "",
            "tax_id": None,
            "logo_b64": None,
            "primary_color": "#ef5425",
            "date_format": "MM/DD/YYYY",
            "decimal_accuracy": 2,
            "currency": "USD",
        }
    else:
        address_parts = filter(
            None,
            [
                company.address_line1,
                company.city,
                company.state,
                company.postal_code,
                company.country,
            ],
        )
        base = {
            "name": company.company_name or "School",
            "address": ", ".join(address_parts),
            "tax_id": company.tax_id,
            "logo_b64": fetch_logo_as_base64(company.logo),
            "primary_color": company.primary_color or "#ef5425",
            "date_format": company.date_format or "MM/DD/YYYY",
            "timezone": company.timezone,
            "decimal_accuracy": company.decimal_accuracy
            if company.decimal_accuracy is not None
            else 2,
            "currency": company.default_currency or "USD",
            "phone": getattr(company, "phone", None),
            "email": getattr(company, "email", None),
        }
    base["motto"] = profile.motto if profile else None
    base["school_code"] = profile.school_code if profile else None
    return base


def ordinal(n: int | None) -> str:
    if n is None:
        return "—"
    if 11 <= n % 100 <= 13:
        return f"{n}th"
    suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{n}{suffix}"


def mark(value) -> str:
    return fmt_mark(value) if value is not None else "—"


def _photos(db: Session, company_id: UUID, student_ids: list[UUID]) -> dict:
    """Each student's School photo as a data URI, when the Exams setting
    prints photos on report cards. The photo is read when the card is
    printed; it is not part of the frozen report."""
    if not student_ids or not get_settings_row(db, company_id).report_card_photos:
        return {}
    students = (
        db.query(SchStudent)
        .filter(
            SchStudent.company_id == company_id,
            SchStudent.id.in_(student_ids),
            SchStudent.photo_key.isnot(None),
        )
        .all()
    )
    return {s.id: photo for s in students if (photo := card_photo(s))}


def card_pdf_ctx(
    db: Session,
    *,
    company_id: UUID,
    rs: ExmReportSet,
    reports: list[ExmStudentReport],
) -> dict:
    """One card per report: the frozen figures of a published set, or the
    live ones of a draft (printed with a DRAFT mark)."""
    draft = rs.status != ReportStatus.published
    live: dict = {}
    if draft:
        from .services.reports import card_payloads

        results = compute_class(db, company_id, rs.school_class, rs.term)
        live = card_payloads(db, company_id, results)
    photos = _photos(db, company_id, [r.student_id for r in reports])
    cards = []
    for report in reports:
        payload = report.snapshot if not draft else live.get(report.student_id)
        if payload is None:
            continue
        cards.append(
            {
                "data": payload,
                "photo": photos.get(report.student_id),
                "conduct": report.conduct,
                "attitude": report.attitude,
                "interest": report.interest,
                "class_teacher_comment": report.class_teacher_comment,
                "head_comment": report.head_comment,
            }
        )
    return {
        "company": company_ctx(db, company_id),
        "report": {
            "title": f"Report card — {rs.school_class.name}",
            "subtitle": f"{rs.term.name}, {rs.term.academic_year.name}",
            "print_date": today(db, company_id),
        },
        "cards": cards,
        "draft": draft,
        "ordinal": ordinal,
        "mark": mark,
    }


def broadsheet_pdf_ctx(db: Session, *, company_id: UUID, sheet: Broadsheet) -> dict:
    return {
        "company": company_ctx(db, company_id),
        "report": {
            "title": f"Broadsheet — {sheet.school_class.name}",
            "subtitle": (
                f"{sheet.term.name}, {sheet.academic_year.name}"
                + (" (published)" if sheet.published else " (draft figures)")
            ),
            "print_date": today(db, company_id),
            "landscape": True,
        },
        "sheet": sheet,
        "ordinal": ordinal,
        "mark": mark,
    }


# ── Exam timetable PDFs ───────────────────────────────────────────────────────

#: What a timetable PDF is arranged by.
TIMETABLE_VIEWS = {
    "overview": "Whole timetable",
    "class": "By class",
    "room": "By room",
    "invigilator": "By invigilator",
}


def _paper(view) -> dict:
    """The paper's cell: its name, and the sitting's notes beneath."""
    return {"text": view.label, "note": view.notes}


def _when_cells(view) -> list[str]:
    return [
        f"{view.date:%a} {view.date.day} {view.date:%b %Y}",
        f"{view.start_time}–{view.end_time}",
    ]


def exam_timetable_pdf_ctx(
    db: Session,
    *,
    company_id: UUID,
    timetable,
    views: list,
    by: str,
    ref_id: UUID | None = None,
) -> dict:
    """Sections of rows, one per class, room or invigilator (one page each),
    or one for the whole timetable day by day. ``ref_id`` keeps one."""
    sections: list[dict] = []
    if by == "overview":
        days: dict = {}
        for v in views:
            days.setdefault(v.date, []).append(v)
        rows = []
        for items in days.values():
            for v in items:
                rooms = "; ".join(
                    f"{r.room.name}: {', '.join(r.classes)}" for r in v.rooms
                )
                roomless = [c.school_class.name for c in v.classes if c.room is None]
                if roomless:
                    rooms = "; ".join(p for p in (rooms, ", ".join(roomless)) if p)
                rows.append(
                    _when_cells(v)
                    + [
                        _paper(v),
                        rooms,
                        ", ".join(i.teacher.name for i in v.invigilators) or "—",
                    ]
                )
        sections.append(
            {
                "heading": None,
                "columns": [
                    "Date",
                    "Time",
                    "Paper",
                    "Classes and rooms",
                    "Invigilators",
                ],
                "rows": rows,
            }
        )
    elif by == "class":
        found: dict = {}
        for v in views:
            for c in v.classes:
                if ref_id is not None and c.school_class.id != ref_id:
                    continue
                entry = found.setdefault(
                    c.school_class.id, {"name": c.school_class.name, "rows": []}
                )
                entry["rows"].append(
                    _when_cells(v) + [_paper(v), c.room.name if c.room else "—"]
                )
        for entry in sorted(found.values(), key=lambda e: e["name"].casefold()):
            sections.append(
                {
                    "heading": entry["name"],
                    "columns": ["Date", "Time", "Paper", "Room"],
                    "rows": entry["rows"],
                }
            )
    elif by == "room":
        found = {}
        for v in views:
            for r in v.rooms:
                if ref_id is not None and r.room.id != ref_id:
                    continue
                entry = found.setdefault(
                    r.room.id,
                    {
                        "name": r.room.name
                        + (f" (seats {r.room.seats})" if r.room.seats else ""),
                        "rows": [],
                    },
                )
                students = str(r.students)
                if r.room.seats:
                    students += f" / {r.room.seats}"
                entry["rows"].append(
                    _when_cells(v)
                    + [
                        _paper(v),
                        ", ".join(r.classes),
                        students,
                        ", ".join(r.invigilators) or "—",
                    ]
                )
        for entry in sorted(found.values(), key=lambda e: e["name"].casefold()):
            sections.append(
                {
                    "heading": entry["name"],
                    "columns": [
                        "Date",
                        "Time",
                        "Paper",
                        "Classes",
                        "Students",
                        "Invigilators",
                    ],
                    "rows": entry["rows"],
                }
            )
    else:
        found = {}
        for v in views:
            for i in v.invigilators:
                if ref_id is not None and i.teacher.id != ref_id:
                    continue
                entry = found.setdefault(
                    i.teacher.id, {"name": i.teacher.name, "rows": []}
                )
                if i.room is not None:
                    where = i.room.name
                    classes = next(
                        (
                            ", ".join(r.classes)
                            for r in v.rooms
                            if r.room.id == i.room.id
                        ),
                        "",
                    )
                else:
                    where = ", ".join(r.room.name for r in v.rooms) or "—"
                    classes = ", ".join(c.school_class.name for c in v.classes)
                entry["rows"].append(_when_cells(v) + [_paper(v), where, classes])
        for entry in sorted(found.values(), key=lambda e: e["name"].casefold()):
            sections.append(
                {
                    "heading": entry["name"],
                    "columns": ["Date", "Time", "Paper", "Room", "Classes"],
                    "rows": entry["rows"],
                }
            )

    term = timetable.term
    return {
        "company": company_ctx(db, company_id),
        "report": {
            "title": timetable.name,
            "subtitle": (
                f"{term.name}, {term.academic_year.name} · {TIMETABLE_VIEWS[by]}"
                + ("" if timetable.status.value == "published" else " (draft)")
            ),
            "print_date": today(db, company_id),
            "landscape": by in ("overview", "room"),
        },
        "sections": sections,
        "notes": timetable.notes,
    }
