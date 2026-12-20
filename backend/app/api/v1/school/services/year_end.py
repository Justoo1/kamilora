"""Year end: next year's classes, their timetables and the whole school's
promotion, from one academic year to a later one.

Each step previews what it would do and is safe to run again: what is
already done is skipped and said so. Classes are copied **at the same grade
level** (teachers stay with the level; decided 2026-12-18): this year's
Primary 3A becomes next year's Primary 3A, and promotion then moves this
year's Primary 3A students into next year's Primary 4A. A copy remembers its
original (``SchClass.previous_class_id``), which the timetable copy and the
default repeat class follow.

Fee structures (step 4) are copied by the Fees app's own route; School
imports nothing from Fees.
"""

from __future__ import annotations

import re
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from core.db import safe_commit, safe_flush
from core.validators import company_today, field_error

from ..models import (
    EnrollmentStatus,
    SchAcademicYear,
    SchClass,
    SchClassSubject,
    SchEnrollment,
    SchGradeLevel,
    SchStudent,
    SchTerm,
    SchTimetableSlot,
)
from ..schemas import (
    BulkDeleteFailure,
    PromotionResult,
    TimetableSlotIn,
    YearEndClassesPreview,
    YearEndClassesResult,
    YearEndClassesRun,
    YearEndClassItem,
    YearEndDone,
    YearEndPromotionClass,
    YearEndPromotionPreview,
    YearEndPromotionRun,
    YearEndPromotionStudent,
    YearEndSkipped,
    YearEndTargetClass,
    YearEndTimetableItem,
    YearEndTimetablePreview,
    YearEndTimetableResult,
    YearEndTimetableRun,
)
from .common import get_or_422, post_note
from .enrollments import (
    CLASS_MODEL,
    check_target,
    move_on,
    note_moves,
)
from .photos import photo_version

PROMOTION_ACTIONS = ("promote", "repeat", "complete")


def _plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


# ── Years ─────────────────────────────────────────────────────────────────────


def years(
    db: Session, from_year_id: UUID, to_year_id: UUID, *, company_id: UUID
) -> tuple[SchAcademicYear, SchAcademicYear]:
    source = get_or_422(
        db,
        SchAcademicYear,
        from_year_id,
        company_id=company_id,
        label="Academic year",
        field="from_year_id",
    )
    target = get_or_422(
        db,
        SchAcademicYear,
        to_year_id,
        company_id=company_id,
        label="Academic year",
        field="to_year_id",
    )
    if target.start_date <= source.start_date:
        raise field_error(
            "to_year_id", f"Next year must start after {source.name} starts."
        )
    return source, target


def _year_classes(db: Session, year_id: UUID) -> list[SchClass]:
    return (
        db.query(SchClass)
        .join(SchGradeLevel, SchGradeLevel.id == SchClass.grade_level_id)
        .filter(SchClass.academic_year_id == year_id)
        .order_by(SchGradeLevel.sequence, func.lower(SchClass.name), SchClass.id)
        .all()
    )


def _counts(db: Session, class_ids: list[UUID]) -> dict[UUID, int]:
    if not class_ids:
        return {}
    rows = (
        db.query(SchEnrollment.class_id, func.count(SchEnrollment.id))
        .filter(
            SchEnrollment.class_id.in_(class_ids),
            SchEnrollment.status == EnrollmentStatus.active,
        )
        .group_by(SchEnrollment.class_id)
        .all()
    )
    return dict(rows)


# ── Step 1: next year's classes ───────────────────────────────────────────────


def _class_plan(cls: SchClass, taken: dict[str, SchClass]) -> YearEndClassItem:
    """What copying ``cls`` into next year would do."""
    item = YearEndClassItem(
        class_id=cls.id,
        name=cls.name,
        grade_level=cls.grade_level.name,
        programme=cls.programme.name if cls.programme else None,
        class_teacher=cls.class_teacher.name if cls.class_teacher else None,
        room=cls.room,
        capacity=cls.capacity,
        subject_count=len(cls.subjects),
        status="create",
    )
    existing = taken.get(cls.name.lower())
    if existing is not None:
        item.status = "exists"
        item.existing_class_id = existing.id
        item.reason = (
            "Already copied."
            if existing.previous_class_id == cls.id
            else f"Next year already has a class named {existing.name}."
        )
        return item
    if not cls.grade_level.is_active:
        item.status = "skip"
        item.reason = f"Grade level {cls.grade_level.name} is inactive."
        return item
    if cls.class_teacher is not None and not cls.class_teacher.is_active:
        item.notes.append(
            f"Class teacher {cls.class_teacher.name} is inactive: left off."
        )
    if cls.programme is not None and not cls.programme.is_active:
        item.notes.append(f"Programme {cls.programme.name} is inactive: left off.")
    for cs in cls.subjects:
        if not cs.subject.is_active:
            item.notes.append(f"Subject {cs.subject.name} is inactive: left off.")
        elif cs.teacher is not None and not cs.teacher.is_active:
            item.notes.append(
                f"{cs.subject.name} teacher {cs.teacher.name} is inactive: no teacher."
            )
    return item


def _taken_names(db: Session, year_id: UUID) -> dict[str, SchClass]:
    return {
        c.name.lower(): c
        for c in db.query(SchClass).filter(SchClass.academic_year_id == year_id)
    }


def classes_preview(
    db: Session, from_year_id: UUID, to_year_id: UUID, *, company_id: UUID
) -> YearEndClassesPreview:
    source, target = years(db, from_year_id, to_year_id, company_id=company_id)
    taken = _taken_names(db, target.id)
    classes = _year_classes(db, source.id)
    counts = _counts(db, [c.id for c in classes])
    items = []
    for cls in classes:
        item = _class_plan(cls, taken)
        item.student_count = counts.get(cls.id, 0)
        items.append(item)
    return YearEndClassesPreview(
        from_year=source.name, to_year=target.name, classes=items
    )


def copy_classes(
    db: Session,
    data: YearEndClassesRun,
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> YearEndClassesResult:
    source, target = years(
        db, data.from_year_id, data.to_year_id, company_id=company_id
    )
    wanted = set(data.class_ids)
    classes = [c for c in _year_classes(db, source.id) if c.id in wanted]
    if len(classes) != len(wanted):
        raise field_error("class_ids", f"Pick classes of {source.name}.")
    taken = _taken_names(db, target.id)
    result = YearEndClassesResult()
    created: list[tuple[SchClass, SchClass, list[str]]] = []
    for cls in classes:
        plan = _class_plan(cls, taken)
        if plan.status != "create":
            result.skipped.append(
                YearEndSkipped(name=cls.name, reason=plan.reason or "")
            )
            continue
        teacher = (
            cls.class_teacher
            if cls.class_teacher and cls.class_teacher.is_active
            else None
        )
        programme = cls.programme if cls.programme and cls.programme.is_active else None
        copy = SchClass(
            company_id=company_id,
            name=cls.name,
            academic_year_id=target.id,
            grade_level_id=cls.grade_level_id,
            programme_id=programme.id if programme else None,
            class_teacher_id=teacher.id if teacher else None,
            capacity=cls.capacity,
            room=cls.room,
            previous_class_id=cls.id,
        )
        db.add(copy)
        db.flush()
        for cs in sorted(cls.subjects, key=lambda r: r.subject.name.lower()):
            if not cs.subject.is_active:
                continue
            subject_teacher = (
                cs.teacher if cs.teacher and cs.teacher.is_active else None
            )
            db.add(
                SchClassSubject(
                    company_id=company_id,
                    class_id=copy.id,
                    subject_id=cs.subject_id,
                    teacher_id=subject_teacher.id if subject_teacher else None,
                    periods_per_week=cs.periods_per_week,
                    double_periods=cs.double_periods,
                    room=cs.room,
                )
            )
        taken[copy.name.lower()] = copy
        created.append((cls, copy, plan.notes))
    safe_flush(db)
    safe_commit(db)
    for cls, copy, notes in created:
        db.refresh(copy)
        body = (
            f"Class created for {target.name}, copied from {cls.name} ({source.name}): "
            f"{_plural(len(copy.subjects), 'subject')}."
        )
        if notes:
            body += "\n" + "\n".join(notes)
        post_note(
            db,
            res_model=CLASS_MODEL,
            res_id=copy.id,
            company_id=company_id,
            actor_id=actor_id,
            body=body,
        )
        result.created.append(YearEndDone(class_id=copy.id, name=copy.name))
    return result


# ── Step 2: timetables ────────────────────────────────────────────────────────


def _first_term(db: Session, year_id: UUID) -> SchTerm | None:
    return (
        db.query(SchTerm)
        .filter(SchTerm.academic_year_id == year_id)
        .order_by(SchTerm.sequence, SchTerm.start_date)
        .first()
    )


def _source_term(
    db: Session, class_id: UUID, year_id: UUID
) -> tuple[SchTerm | None, int]:
    """The last term of the year in which this class had lessons, and how many."""
    row = (
        db.query(SchTerm, func.count(SchTimetableSlot.id))
        .join(SchTimetableSlot, SchTimetableSlot.term_id == SchTerm.id)
        .filter(
            SchTerm.academic_year_id == year_id, SchTimetableSlot.class_id == class_id
        )
        .group_by(SchTerm.id)
        .order_by(SchTerm.sequence.desc())
        .first()
    )
    return (row[0], row[1]) if row else (None, 0)


def _lesson_count(db: Session, class_id: UUID, term_id: UUID) -> int:
    return (
        db.query(func.count(SchTimetableSlot.id))
        .filter(
            SchTimetableSlot.class_id == class_id, SchTimetableSlot.term_id == term_id
        )
        .scalar()
    )


def _copies(
    db: Session, source: SchAcademicYear, target: SchAcademicYear
) -> list[SchClass]:
    """Next year's classes copied from this year's."""
    originals = {
        row.id
        for row in db.query(SchClass.id).filter(SchClass.academic_year_id == source.id)
    }
    return [c for c in _year_classes(db, target.id) if c.previous_class_id in originals]


def timetables_preview(
    db: Session, from_year_id: UUID, to_year_id: UUID, *, company_id: UUID
) -> YearEndTimetablePreview:
    source, target = years(db, from_year_id, to_year_id, company_id=company_id)
    term = _first_term(db, target.id)
    out = YearEndTimetablePreview(
        from_year=source.name,
        to_year=target.name,
        term_id=term.id if term else None,
        term=term.name if term else None,
    )
    if term is None:
        return out
    by_id = {
        c.id: c
        for c in db.query(SchClass).filter(SchClass.academic_year_id == source.id)
    }
    for copy in _copies(db, source, target):
        original = by_id[copy.previous_class_id]
        src_term, lessons = _source_term(db, original.id, source.id)
        item = YearEndTimetableItem(
            class_id=copy.id,
            name=copy.name,
            from_class=original.name,
            source_term=src_term.name if src_term else None,
            lessons=lessons,
            status="copy",
        )
        already = _lesson_count(db, copy.id, term.id)
        if already:
            item.status = "exists"
            item.reason = f"Already has {_plural(already, 'lesson')} in {term.name}."
        elif src_term is None:
            item.status = "skip"
            item.reason = f"{original.name} had no timetable in {source.name}."
        out.classes.append(item)
    return out


def _copy_grid(
    db: Session,
    copy: SchClass,
    original: SchClass,
    src_term: SchTerm,
    term: SchTerm,
    *,
    company_id: UUID,
) -> tuple[int, str | None]:
    """Place ``original``'s lessons of ``src_term`` in ``copy``'s grid for
    ``term``. Returns (lessons placed, reason it was refused)."""
    from .timetable import check_grid_rows, place_rows

    by_subject = {cs.subject_id: cs for cs in copy.subjects}
    rows: list[TimetableSlotIn] = []
    dropped: list[str] = []
    for slot in (
        db.query(SchTimetableSlot)
        .filter(
            SchTimetableSlot.class_id == original.id,
            SchTimetableSlot.term_id == src_term.id,
        )
        .all()
    ):
        cs = by_subject.get(slot.class_subject.subject_id)
        if cs is None:
            dropped.append(slot.class_subject.subject.name)
            continue
        fields = {
            "weekday": slot.weekday,
            "period_id": slot.period_id,
            "class_subject_id": cs.id,
            "room": slot.room,
            "pinned": slot.pinned,
        }
        # A lesson taught by the subject's own teacher follows the copy's
        # subject teacher; one given to someone else keeps them if active.
        if slot.teacher_id != slot.class_subject.teacher_id:
            fields["teacher_id"] = (
                slot.teacher_id if slot.teacher and slot.teacher.is_active else None
            )
        rows.append(TimetableSlotIn(**fields))
    if not rows:
        return 0, "None of its subjects are taught in the copy."
    grid = check_grid_rows(db, company_id=company_id, cls=copy, term=term, rows=rows)
    if grid.errors:
        return 0, " ".join(grid.messages)
    place_rows(db, company_id=company_id, cls=copy, term=term, grid=grid)
    note = ""
    if dropped:
        note = (
            " Left out (subject not in the copy): "
            + ", ".join(sorted(set(dropped)))
            + "."
        )
    return len(rows), note or None


def copy_timetables(
    db: Session,
    data: YearEndTimetableRun,
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> YearEndTimetableResult:
    source, target = years(
        db, data.from_year_id, data.to_year_id, company_id=company_id
    )
    term = _first_term(db, target.id)
    if term is None:
        raise field_error(
            "to_year_id", f"{target.name} has no terms yet. Add them first."
        )
    copies = {c.id: c for c in _copies(db, source, target)}
    if any(cid not in copies for cid in data.class_ids):
        raise field_error("class_ids", f"Pick classes copied from {source.name}.")
    originals = {
        c.id: c
        for c in db.query(SchClass).filter(SchClass.academic_year_id == source.id)
    }
    result = YearEndTimetableResult(term=term.name)
    for class_id in dict.fromkeys(data.class_ids):
        copy = copies[class_id]
        original = originals[copy.previous_class_id]
        if _lesson_count(db, copy.id, term.id):
            result.skipped.append(
                YearEndSkipped(
                    name=copy.name, reason=f"Already has a timetable for {term.name}."
                )
            )
            continue
        src_term, _ = _source_term(db, original.id, source.id)
        if src_term is None:
            result.skipped.append(
                YearEndSkipped(
                    name=copy.name,
                    reason=f"{original.name} had no timetable in {source.name}.",
                )
            )
            continue
        placed, reason = _copy_grid(
            db, copy, original, src_term, term, company_id=company_id
        )
        if not placed:
            result.skipped.append(YearEndSkipped(name=copy.name, reason=reason or ""))
            continue
        post_note(
            db,
            res_model=CLASS_MODEL,
            res_id=copy.id,
            company_id=company_id,
            actor_id=actor_id,
            body=f"Timetable for {term.name} copied from {original.name} "
            f"({src_term.name}, {source.name}): {_plural(placed, 'lesson')}."
            + (reason or ""),
        )
        result.copied.append(
            YearEndDone(class_id=copy.id, name=copy.name, lessons=placed)
        )
    return result


# ── Step 3: promote the school ────────────────────────────────────────────────


def _level_key(name: str) -> str:
    return " ".join(name.split()).lower()


def _swap_level(name: str, old: str, new: str) -> str | None:
    """ "Primary 3A" with "Primary 3" → "Primary 4" is "Primary 4A"."""
    pattern = re.compile(re.escape(" ".join(old.split())), re.IGNORECASE)
    squashed = " ".join(name.split())
    if not pattern.search(squashed):
        return None
    return pattern.sub(new, squashed, count=1)


def _target_option(cls: SchClass, count: int) -> YearEndTargetClass:
    return YearEndTargetClass(
        id=cls.id,
        name=cls.name,
        grade_level_id=cls.grade_level_id,
        grade_level=cls.grade_level.name,
        grade_sequence=cls.grade_level.sequence,
        programme=cls.programme.name if cls.programme else None,
        capacity=cls.capacity,
        student_count=count,
    )


def _pick(
    candidates: list[SchClass], source: SchClass, wanted_name: str | None
) -> SchClass | None:
    if wanted_name:
        for c in candidates:
            if _level_key(c.name) == _level_key(wanted_name):
                return c
    same_programme = [c for c in candidates if c.programme_id == source.programme_id]
    if len(same_programme) == 1:
        return same_programme[0]
    if len(candidates) == 1:
        return candidates[0]
    return None


def promotion_preview(
    db: Session, from_year_id: UUID, to_year_id: UUID, *, company_id: UUID
) -> YearEndPromotionPreview:
    source, target = years(db, from_year_id, to_year_id, company_id=company_id)
    levels = (
        db.query(SchGradeLevel)
        .filter(
            SchGradeLevel.company_id == company_id, SchGradeLevel.is_active.is_(True)
        )
        .order_by(SchGradeLevel.sequence, func.lower(SchGradeLevel.name))
        .all()
    )
    next_level: dict[UUID, SchGradeLevel | None] = {}
    for cls_level in db.query(SchGradeLevel).filter(
        SchGradeLevel.company_id == company_id
    ):
        higher = [lv for lv in levels if lv.sequence > cls_level.sequence]
        next_level[cls_level.id] = higher[0] if higher else None

    next_classes = _year_classes(db, target.id)
    next_counts = _counts(db, [c.id for c in next_classes])
    out = YearEndPromotionPreview(
        from_year=source.name,
        to_year=target.name,
        targets=[_target_option(c, next_counts.get(c.id, 0)) for c in next_classes],
    )
    classes = _year_classes(db, source.id)
    for cls in classes:
        rows = (
            db.query(SchEnrollment)
            .join(SchStudent, SchStudent.id == SchEnrollment.student_id)
            .filter(
                SchEnrollment.class_id == cls.id,
                SchEnrollment.status == EnrollmentStatus.active,
            )
            .order_by(
                func.lower(SchStudent.last_name), func.lower(SchStudent.first_name)
            )
            .all()
        )
        if not rows:
            continue
        up = next_level.get(cls.grade_level_id)
        item = YearEndPromotionClass(
            class_id=cls.id,
            name=cls.name,
            grade_level=cls.grade_level.name,
            grade_sequence=cls.grade_level.sequence,
            next_grade_level=up.name if up else None,
            students=[
                YearEndPromotionStudent(
                    student_id=e.student_id,
                    student_number=e.student.student_number,
                    full_name=e.student.full_name,
                    gender=e.student.gender,
                    photo_version=photo_version(e.student),
                )
                for e in rows
            ],
        )
        same_level = [c for c in next_classes if c.grade_level_id == cls.grade_level_id]
        copied = [c for c in same_level if c.previous_class_id == cls.id]
        repeat = copied[0] if copied else _pick(same_level, cls, cls.name)
        item.repeat_class_id = repeat.id if repeat else None
        if up is None:
            item.action = "complete"
        else:
            item.action = "promote"
            candidates = [c for c in next_classes if c.grade_level_id == up.id]
            promote_to = _pick(
                candidates, cls, _swap_level(cls.name, cls.grade_level.name, up.name)
            )
            item.target_class_id = promote_to.id if promote_to else None
            if promote_to is None:
                if candidates:
                    item.note = f"Pick the {up.name} class for {cls.name}."
                elif any(c.grade_level_id == up.id for c in classes):
                    item.note = f"{target.name} has no {up.name} class yet: copy the classes first."
                else:
                    item.note = (
                        f"{target.name} has no {up.name} class: add one in Classes, "
                        "or pick another outcome."
                    )
        out.classes.append(item)
    return out


def promote_school(
    db: Session,
    data: YearEndPromotionRun,
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> PromotionResult:
    source, target_year = years(
        db, data.from_year_id, data.to_year_id, company_id=company_id
    )
    today = company_today(db, company_id)
    ended_on = min(today, source.end_date)

    classes = {
        c.id: c for c in db.query(SchClass).filter(SchClass.company_id == company_id)
    }
    groups: dict[tuple[UUID, str, UUID | None], list[UUID]] = {}
    failed: list[BulkDeleteFailure] = []
    names = {
        s.id: s.full_name
        for s in db.query(SchStudent).filter(
            SchStudent.company_id == company_id,
            SchStudent.id.in_([m.student_id for m in data.moves]),
        )
    }
    seen: set[UUID] = set()
    for move in data.moves:
        label = names.get(move.student_id, str(move.student_id))
        if move.student_id in seen:
            failed.append(
                BulkDeleteFailure(
                    id=move.student_id, label=label, reason="Listed twice."
                )
            )
            continue
        seen.add(move.student_id)
        source_cls = classes.get(move.class_id)
        if source_cls is None or source_cls.academic_year_id != source.id:
            failed.append(
                BulkDeleteFailure(
                    id=move.student_id,
                    label=label,
                    reason=f"Not a class of {source.name}.",
                )
            )
            continue
        target_id = move.target_class_id if move.action != "complete" else None
        if move.action != "complete":
            tgt = classes.get(target_id) if target_id else None
            if tgt is None:
                failed.append(
                    BulkDeleteFailure(
                        id=move.student_id,
                        label=label,
                        reason="Pick the class they go to.",
                    )
                )
                continue
            if tgt.academic_year_id != target_year.id:
                failed.append(
                    BulkDeleteFailure(
                        id=move.student_id,
                        label=label,
                        reason=f"{tgt.name} is not a class of {target_year.name}.",
                    )
                )
                continue
        groups.setdefault((move.class_id, move.action, target_id), []).append(
            move.student_id
        )

    done: list[tuple] = []
    for (class_id, action, target_id), student_ids in groups.items():
        source_cls = classes[class_id]
        tgt = classes.get(target_id) if target_id else None
        nested = None
        try:
            if tgt is not None:
                check_target(source_cls, action, tgt)
            # A savepoint per class: a full target class refuses that class's
            # students and leaves the others' moves in place.
            nested = db.begin_nested()
            moved, group_failed = move_on(
                db, source_cls, action, tgt, student_ids, ended_on=ended_on
            )
            nested.commit()
        except HTTPException as exc:
            if nested is not None and nested.is_active:
                nested.rollback()
            reason = _reason(exc)
            failed += [
                BulkDeleteFailure(id=sid, label=names.get(sid, str(sid)), reason=reason)
                for sid in student_ids
            ]
            continue
        failed += group_failed
        if moved:
            done.append((source_cls, action, tgt, moved))
    safe_commit(db)
    for source_cls, action, tgt, moved in done:
        note_moves(
            db, source_cls, action, tgt, moved, company_id=company_id, actor_id=actor_id
        )
    return PromotionResult(moved=sum(len(m) for *_, m in done), failed=failed)


def _reason(exc: HTTPException) -> str:
    detail = exc.detail
    if isinstance(detail, dict):
        fields = detail.get("fields") or {}
        if fields:
            return " ".join(str(v) for v in fields.values())
        return str(detail.get("message") or detail)
    return str(detail)
