"""The score sheet in Excel: export it, fill it in, import it back.

Layout of the "Scores" sheet:

- row 1  the title: "Primary 3A · Mathematics · Term 1 2025/26"
- row 2  how to fill it in
- row 3  headers: Student number, Student name, then "<assessment> (/<max>)"
- row 4  hidden: "ids" in A4 and each assessment's id above its column
- then one row per student with what is saved (a mark, ABS, EX or blank)

Importing matches students by number and assessments by the hidden id row
(by header text when that row is missing). A blank cell leaves the saved
score as it is. The check and the import run the same evaluation; the
import writes everything in one go, rows with errors skipped.
"""

from __future__ import annotations

import io
import re
from decimal import Decimal, InvalidOperation
from uuid import UUID

from fastapi import HTTPException, UploadFile
from sqlalchemy.orm import Session

from api.v1.school.models import SchClassSubject, SchTerm

from ..models import MAX_MARKS, ScoreStatus
from ..schemas import ImportOutcome, ImportRow, ScoreIn
from .common import Caller, fmt_mark, term_label
from .sheet import (
    SheetState,
    apply_scores,
    guard_edit,
    load_pair,
    load_state,
    score_text,
)

XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
MAX_BYTES = 5 * 1024 * 1024
TITLE_ROW, HELP_ROW, HEADER_ROW, IDS_ROW = 1, 2, 3, 4
FIRST_DATA_ROW = 5
HELP = (
    "Enter a mark, ABS for absent or EX for exempt. Leave a cell blank to keep "
    "what is saved. Don't change the student numbers or the column headings."
)

_ABSENT = {"abs", "a", "absent"}
_EXEMPT = {"ex", "exempt", "e"}


def _header(a) -> str:
    return f"{a.name} (/{fmt_mark(a.max_marks)})"


def _cell_value(score) -> object:
    if score is None:
        return None
    if score.status == ScoreStatus.absent:
        return "ABS"
    if score.status == ScoreStatus.exempt:
        return "EX"
    value = Decimal(score.score)
    return int(value) if value == value.to_integral_value() else float(value)


def file_name(cs: SchClassSubject, term: SchTerm) -> str:
    raw = f"scores-{cs.school_class.name}-{cs.subject.name}-{term.name}"
    return re.sub(r"[^a-z0-9]+", "-", raw.lower()).strip("-") + ".xlsx"


def export_sheet(
    db: Session, cs_id: UUID, term_id: UUID, *, company_id: UUID
) -> tuple[bytes, str]:
    from openpyxl import Workbook
    from openpyxl.styles import Font

    cs, term = load_pair(db, cs_id, term_id, company_id=company_id)
    _, state = load_state(db, cs, term, company_id=company_id)
    book = Workbook()
    sheet = book.active
    sheet.title = "Scores"
    sheet.cell(
        TITLE_ROW, 1, f"{cs.school_class.name} · {cs.subject.name} · {term_label(term)}"
    )
    sheet.cell(TITLE_ROW, 1).font = Font(bold=True, size=13)
    sheet.cell(HELP_ROW, 1, HELP)
    headers = [
        "Student number",
        "Student name",
        *(_header(a) for a in state.assessments),
    ]
    for col, text in enumerate(headers, start=1):
        sheet.cell(HEADER_ROW, col, text).font = Font(bold=True)
    sheet.cell(IDS_ROW, 1, "ids")
    for col, a in enumerate(state.assessments, start=3):
        sheet.cell(IDS_ROW, col, str(a.id))
    sheet.row_dimensions[IDS_ROW].hidden = True
    for r, student in enumerate(state.roster, start=FIRST_DATA_ROW):
        sheet.cell(r, 1, student.student_number)
        sheet.cell(r, 2, student.full_name)
        saved = state.scores.get(student.id, {})
        for col, a in enumerate(state.assessments, start=3):
            sheet.cell(r, col, _cell_value(saved.get(a.id)))
    sheet.column_dimensions["A"].width = 16
    sheet.column_dimensions["B"].width = 28
    buf = io.BytesIO()
    book.save(buf)
    return buf.getvalue(), file_name(cs, term)


# ── Import ────────────────────────────────────────────────────────────────────


async def _read(file: UploadFile) -> list[tuple]:
    content = await file.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise HTTPException(413, "The file is larger than 5 MB.")
    if not (file.filename or "").lower().endswith(".xlsx"):
        raise HTTPException(422, "Upload the .xlsx file exported from the score sheet.")
    from openpyxl import load_workbook

    try:
        book = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception as exc:  # openpyxl raises several unrelated types
        raise HTTPException(
            422, "That file couldn't be read as an Excel workbook."
        ) from exc
    sheet = book["Scores"] if "Scores" in book.sheetnames else book.active
    return [tuple(row) for row in sheet.iter_rows(values_only=True)]


def _text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value).strip()


def _columns(
    rows: list[tuple], state: SheetState
) -> tuple[dict[int, object], list[str], int]:
    """column index → assessment, problems with the file, first data row."""
    by_id = {str(a.id): a for a in state.assessments}
    by_header = {_header(a).casefold(): a for a in state.assessments}
    by_name = {a.name.casefold(): a for a in state.assessments}
    header_i = next(
        (
            i
            for i, row in enumerate(rows)
            if row and _text(row[0]).casefold() == "student number"
        ),
        None,
    )
    if header_i is None:
        return {}, ["The file has no 'Student number' heading row."], 0
    header = rows[header_i]
    ids_row = (
        rows[header_i + 1]
        if header_i + 1 < len(rows)
        and rows[header_i + 1]
        and _text(rows[header_i + 1][0]).casefold() == "ids"
        else None
    )
    first = header_i + (2 if ids_row is not None else 1)
    columns: dict[int, object] = {}
    errors: list[str] = []
    for col in range(2, len(header)):
        title = _text(header[col])
        key = _text(ids_row[col]) if ids_row is not None and col < len(ids_row) else ""
        if not title and not key:
            continue
        a = by_id.get(key) if key else None
        if a is None:
            a = by_header.get(title.casefold()) or by_name.get(
                re.sub(r"\s*\(/[^)]*\)\s*$", "", title).casefold()
            )
        if a is None:
            errors.append(
                f"Column '{title or key}' is not an assessment of this subject and term."
            )
            continue
        if a in columns.values():
            errors.append(f"{a.name} appears in two columns.")
            continue
        columns[col] = a
    if not columns and not errors:
        errors.append("The file has no assessment columns.")
    return columns, errors, first


def _parse(
    value, assessment, errors: list[str]
) -> tuple[bool, ScoreStatus | None, Decimal | None]:
    """(given, status, score). A blank cell is not given."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return False, None, None
    text = _text(value)
    lowered = text.casefold()
    if lowered in _ABSENT:
        return True, ScoreStatus.absent, None
    if lowered in _EXEMPT:
        return True, ScoreStatus.exempt, None
    try:
        number = Decimal(str(value)) if not isinstance(value, str) else Decimal(text)
    except InvalidOperation:
        errors.append(f"{assessment.name}: '{text}' is not a mark, ABS or EX.")
        return False, None, None
    if not number.is_finite():
        errors.append(f"{assessment.name}: '{text}' is not a mark.")
        return False, None, None
    if number < 0:
        errors.append(f"{assessment.name}: a mark can't be negative.")
        return False, None, None
    if number != number.quantize(Decimal("0.01")):
        # Floats from Excel carry noise: 12.3 arrives as 12.300000000000001.
        rounded = number.quantize(Decimal("0.01"))
        if abs(number - rounded) > Decimal("0.0000001"):
            errors.append(
                f"{assessment.name}: '{text}' has more than 2 decimal places."
            )
            return False, None, None
        number = rounded
    if number > Decimal(assessment.max_marks) or number > MAX_MARKS:
        errors.append(
            f"{assessment.name}: {fmt_mark(number)} is above the most marks "
            f"({fmt_mark(assessment.max_marks)})."
        )
        return False, None, None
    return True, ScoreStatus.scored, number.quantize(Decimal("0.01"))


def evaluate(
    rows: list[tuple], state: SheetState
) -> tuple[ImportOutcome, list[ScoreIn]]:
    columns, file_errors, first = _columns(rows, state)
    on = {s.student_number.strip().casefold(): s for s in state.roster}
    off = {s.student_number.strip().casefold(): s for s in state.off_roster}
    out_rows: list[ImportRow] = []
    to_save: list[ScoreIn] = []
    seen: set[str] = set()
    cs = state.cs
    if not file_errors or columns:
        for index in range(first, len(rows)):
            row = rows[index]
            if not row or all(
                v is None or (isinstance(v, str) and not v.strip()) for v in row
            ):
                continue
            number = _text(row[0])
            item = ImportRow(
                row_number=index + 1, student_number=number, action="unchanged"
            )
            key = number.casefold()
            student = on.get(key)
            item.label = (
                student.full_name if student else _text(row[1] if len(row) > 1 else "")
            )
            if not number:
                item.errors.append("Student number is missing.")
            elif key in seen:
                item.errors.append(f"Student {number} is listed twice.")
            elif student is None:
                if key in off:
                    item.errors.append(
                        f"{off[key].full_name} no longer takes {cs.subject.name} in "
                        f"{cs.school_class.name}."
                    )
                else:
                    item.errors.append(
                        f"No student numbered {number} takes {cs.subject.name} in "
                        f"{cs.school_class.name} this term."
                    )
            seen.add(key)
            pending: list[ScoreIn] = []
            if student is not None:
                saved = state.scores.get(student.id, {})
                for col, a in columns.items():
                    value = row[col] if col < len(row) else None
                    given, status_, score = _parse(value, a, item.errors)
                    if not given:
                        continue
                    current = saved.get(a.id)
                    old = (
                        (
                            current.status,
                            Decimal(current.score)
                            if current.score is not None
                            else None,
                        )
                        if current is not None
                        else (None, None)
                    )
                    if old == (status_, score):
                        continue
                    pending.append(
                        ScoreIn(
                            assessment_id=a.id,
                            student_id=student.id,
                            status=status_,
                            score=score,
                            remark=current.remark if current is not None else None,
                        )
                    )
                    item.changes.append(
                        f"{a.name}: {score_text(*old)} → {score_text(status_, score)}"
                    )
            if item.errors:
                item.action = "error"
                item.changes = []
            elif pending:
                item.action = "update"
                to_save.extend(pending)
            out_rows.append(item)
    outcome = ImportOutcome(
        total_rows=len(out_rows),
        updated=sum(1 for r in out_rows if r.action == "update"),
        unchanged=sum(1 for r in out_rows if r.action == "unchanged"),
        error_count=sum(1 for r in out_rows if r.action == "error"),
        file_errors=file_errors,
        rows=out_rows,
    )
    return outcome, to_save


async def check_file(
    db: Session,
    cs_id: UUID,
    term_id: UUID,
    file: UploadFile,
    *,
    company_id: UUID,
    caller: Caller,
) -> ImportOutcome:
    cs, term = load_pair(db, cs_id, term_id, company_id=company_id)
    guard_edit(db, caller, cs, term)
    rows = await _read(file)
    _, state = load_state(db, cs, term, company_id=company_id)
    outcome, _ = evaluate(rows, state)
    return outcome


async def import_file(
    db: Session,
    cs_id: UUID,
    term_id: UUID,
    file: UploadFile,
    *,
    company_id: UUID,
    caller: Caller,
) -> ImportOutcome:
    cs, term = load_pair(db, cs_id, term_id, company_id=company_id)
    guard_edit(db, caller, cs, term)
    rows = await _read(file)
    _, state = load_state(db, cs, term, company_id=company_id)
    outcome, to_save = evaluate(rows, state)
    # A problem with the file itself (an unknown column, a column twice)
    # means it isn't the sheet it should be: nothing is written.
    if to_save and not outcome.file_errors:
        apply_scores(
            db,
            state,
            to_save,
            company_id=company_id,
            actor_id=caller.user_id,
            heading=f"Scores imported from {file.filename or 'a file'}",
        )
    elif outcome.file_errors:
        outcome.updated = 0
    return outcome
