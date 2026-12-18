"""Configuration: the school's weights and pass mark, assessment types,
grading scales and the comment bank."""

from __future__ import annotations

from decimal import Decimal
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session

from api.v1.school.models import SchGradeLevel, SchSubject
from core.db import safe_commit, safe_flush
from core.validators import field_error, name_taken, normalize_name

from ..models import (
    CommentKind,
    Component,
    ExmAssessment,
    ExmAssessmentType,
    ExmCommentTemplate,
    ExmGradeBand,
    ExmGradingScale,
    ExmScaleGradeLevel,
    ExmSettings,
)
from ..schemas import (
    AssessmentTypeIn,
    AssessmentTypeOut,
    AssessmentTypePatch,
    BandOut,
    CommentTemplateIn,
    CommentTemplateOut,
    CommentTemplatePatch,
    Ref,
    ScaleIn,
    ScaleListItem,
    ScaleOut,
    SettingsIn,
    SettingsOut,
)
from .common import (
    as_float,
    band_max,
    conflict,
    fmt_mark,
    get_or_404,
    get_settings_row,
    post_note,
)

COMPONENT_LABELS = {
    Component.class_score: "Class score",
    Component.exam: "Exam score",
}

COMMENT_KIND_LABELS = {
    CommentKind.class_teacher: "Class teacher",
    CommentKind.head: "Head teacher",
}


# ── Settings ──────────────────────────────────────────────────────────────────


def _settings_out(row: ExmSettings) -> SettingsOut:
    scale = row.default_scale
    return SettingsOut(
        class_score_weight=row.class_score_weight,
        exam_weight=row.exam_weight,
        pass_mark=float(row.pass_mark),
        default_scale=Ref(id=scale.id, name=scale.name) if scale else None,
        report_card_photos=bool(row.report_card_photos),
    )


def get_settings(db: Session, *, company_id: UUID) -> SettingsOut:
    return _settings_out(get_settings_row(db, company_id))


def update_settings(db: Session, data: SettingsIn, *, company_id: UUID) -> SettingsOut:
    row = get_settings_row(db, company_id)
    if data.default_scale_id is not None:
        scale = (
            db.query(ExmGradingScale)
            .filter(
                ExmGradingScale.id == data.default_scale_id,
                ExmGradingScale.company_id == company_id,
            )
            .first()
        )
        if scale is None:
            raise field_error("default_scale_id", "Grading scale not found.")
    row.class_score_weight = data.class_score_weight
    row.exam_weight = data.exam_weight
    row.pass_mark = data.pass_mark
    row.default_scale_id = data.default_scale_id
    if data.report_card_photos is not None:
        row.report_card_photos = data.report_card_photos
    safe_commit(db)
    db.refresh(row)
    return _settings_out(row)


# ── Assessment types ──────────────────────────────────────────────────────────


def _type_counts(db: Session, ids: list[UUID]) -> dict[UUID, int]:
    if not ids:
        return {}
    return dict(
        db.query(ExmAssessment.type_id, func.count(ExmAssessment.id))
        .filter(ExmAssessment.type_id.in_(ids))
        .group_by(ExmAssessment.type_id)
        .all()
    )


def _type_out(row: ExmAssessmentType, count: int) -> AssessmentTypeOut:
    return AssessmentTypeOut(
        id=row.id,
        name=row.name,
        component=row.component,
        sequence=row.sequence,
        is_active=row.is_active,
        assessment_count=count,
    )


def list_types(
    db: Session, *, company_id: UUID, include_inactive: bool = False
) -> list[AssessmentTypeOut]:
    get_settings_row(db, company_id)
    q = db.query(ExmAssessmentType).filter(ExmAssessmentType.company_id == company_id)
    if not include_inactive:
        q = q.filter(ExmAssessmentType.is_active.is_(True))
    rows = q.order_by(
        ExmAssessmentType.sequence, func.lower(ExmAssessmentType.name)
    ).all()
    counts = _type_counts(db, [r.id for r in rows])
    return [_type_out(r, counts.get(r.id, 0)) for r in rows]


def _type_name_taken(db, company_id, name, exclude_id=None) -> bool:
    return name_taken(
        db,
        ExmAssessmentType.name,
        name,
        scope=(ExmAssessmentType.company_id == company_id,),
        exclude_id=exclude_id,
        id_column=ExmAssessmentType.id,
    )


def create_type(
    db: Session, data: AssessmentTypeIn, *, company_id: UUID
) -> AssessmentTypeOut:
    get_settings_row(db, company_id)
    name = normalize_name(data.name)
    if _type_name_taken(db, company_id, name):
        raise field_error("name", f"An assessment type named '{name}' already exists.")
    row = ExmAssessmentType(
        company_id=company_id,
        name=name,
        component=data.component,
        sequence=data.sequence,
        is_active=data.is_active,
    )
    db.add(row)
    safe_commit(db)
    db.refresh(row)
    return _type_out(row, 0)


def update_type(
    db: Session, type_id: UUID, data: AssessmentTypePatch, *, company_id: UUID
) -> AssessmentTypeOut:
    row = get_or_404(
        db, ExmAssessmentType, type_id, company_id=company_id, label="Assessment type"
    )
    patch = data.model_dump(exclude_unset=True)
    if "name" in patch:
        if patch["name"] is None:
            raise field_error("name", "Name is required.")
        name = normalize_name(patch["name"])
        if _type_name_taken(db, company_id, name, exclude_id=row.id):
            raise field_error(
                "name", f"An assessment type named '{name}' already exists."
            )
        row.name = name
    for key in ("component", "sequence", "is_active"):
        if key in patch:
            if patch[key] is None:
                raise field_error(
                    key, f"{key.replace('_', ' ').capitalize()} is required."
                )
            setattr(row, key, patch[key])
    safe_commit(db)
    db.refresh(row)
    return _type_out(row, _type_counts(db, [row.id]).get(row.id, 0))


def delete_type(db: Session, type_id: UUID, *, company_id: UUID) -> None:
    row = get_or_404(
        db, ExmAssessmentType, type_id, company_id=company_id, label="Assessment type"
    )
    n = _type_counts(db, [row.id]).get(row.id, 0)
    if n:
        raise conflict(
            f"{row.name} is used by {n} assessment{'s' if n != 1 else ''} and can't "
            "be deleted. Make it inactive instead."
        )
    db.delete(row)
    safe_commit(db)


# ── Grading scales ────────────────────────────────────────────────────────────


def _bands_out(scale: ExmGradingScale) -> list[BandOut]:
    tops = band_max(list(scale.bands))
    ordered = sorted(scale.bands, key=lambda b: b.min_score, reverse=True)
    return [
        BandOut(
            id=b.id,
            grade=b.grade,
            min_score=float(b.min_score),
            max_score=float(tops[b.id]),
            interpretation=b.interpretation,
            points=as_float(Decimal(b.points)) if b.points is not None else None,
        )
        for b in ordered
    ]


def _levels(scale: ExmGradingScale) -> list[Ref]:
    levels = sorted(
        (link.grade_level for link in scale.grade_level_links),
        key=lambda g: (g.sequence, g.name.lower()),
    )
    return [Ref(id=g.id, name=g.name) for g in levels]


def _scale_item(scale: ExmGradingScale, default_id: UUID | None) -> ScaleListItem:
    return ScaleListItem(
        id=scale.id,
        name=scale.name,
        description=scale.description,
        bands=_bands_out(scale),
        grade_levels=_levels(scale),
        is_default=scale.id == default_id,
        show_aggregate=scale.show_aggregate,
    )


def _scale_out(scale: ExmGradingScale, default_id: UUID | None) -> ScaleOut:
    item = _scale_item(scale, default_id)
    return ScaleOut(
        **item.model_dump(),
        aggregate_subjects=[
            Ref(id=s.id, name=s.name) for s in scale.aggregate_subjects
        ],
        aggregate_best_of=scale.aggregate_best_of,
    )


def list_scales(db: Session, *, company_id: UUID) -> list[ScaleListItem]:
    settings = get_settings_row(db, company_id)
    rows = (
        db.query(ExmGradingScale)
        .filter(ExmGradingScale.company_id == company_id)
        .order_by(func.lower(ExmGradingScale.name))
        .all()
    )
    return [_scale_item(r, settings.default_scale_id) for r in rows]


def get_scale(db: Session, scale_id: UUID, *, company_id: UUID) -> ScaleOut:
    settings = get_settings_row(db, company_id)
    row = get_or_404(
        db, ExmGradingScale, scale_id, company_id=company_id, label="Grading scale"
    )
    return _scale_out(row, settings.default_scale_id)


def _check_scale(
    db: Session, data: ScaleIn, *, company_id: UUID, exclude_id: UUID | None = None
) -> tuple[list[SchGradeLevel], list[SchSubject]]:
    errors: dict[str, str] = {}
    name = normalize_name(data.name)
    if name_taken(
        db,
        ExmGradingScale.name,
        name,
        scope=(ExmGradingScale.company_id == company_id,),
        exclude_id=exclude_id,
        id_column=ExmGradingScale.id,
    ):
        errors["name"] = f"A grading scale named '{name}' already exists."
    mins: dict[Decimal, int] = {}
    grades: dict[str, int] = {}
    for i, band in enumerate(data.bands):
        if band.min_score >= 100:
            errors[f"bands.{i}.min_score"] = "Lowest score must be below 100."
        if band.min_score in mins:
            errors[f"bands.{i}.min_score"] = (
                f"Another band already starts at {fmt_mark(band.min_score)}."
            )
        mins.setdefault(band.min_score, i)
        key = band.grade.casefold()
        if key in grades:
            errors[f"bands.{i}.grade"] = f"Grade {band.grade} is listed twice."
        grades.setdefault(key, i)
    if Decimal(0) not in mins:
        errors["bands"] = "One band must start at 0, so every score has a grade."

    levels = []
    if data.grade_level_ids:
        found = {
            g.id: g
            for g in db.query(SchGradeLevel).filter(
                SchGradeLevel.company_id == company_id,
                SchGradeLevel.id.in_(data.grade_level_ids),
            )
        }
        for gid in dict.fromkeys(data.grade_level_ids):
            if gid not in found:
                errors["grade_level_ids"] = "Grade level not found."
                continue
            levels.append(found[gid])
        taken = (
            db.query(ExmScaleGradeLevel)
            .filter(
                ExmScaleGradeLevel.company_id == company_id,
                ExmScaleGradeLevel.grade_level_id.in_([g.id for g in levels]),
            )
            .all()
        )
        for link in taken:
            if exclude_id is None or link.scale_id != exclude_id:
                errors["grade_level_ids"] = (
                    f"{link.grade_level.name} already uses the {link.scale.name} scale."
                )
                break
    subjects = []
    if data.aggregate_subject_ids:
        found_s = {
            s.id: s
            for s in db.query(SchSubject).filter(
                SchSubject.company_id == company_id,
                SchSubject.id.in_(data.aggregate_subject_ids),
            )
        }
        for sid in dict.fromkeys(data.aggregate_subject_ids):
            if sid not in found_s:
                errors["aggregate_subject_ids"] = "Subject not found."
                continue
            subjects.append(found_s[sid])
    if data.show_aggregate and not subjects and data.aggregate_best_of == 0:
        errors["aggregate_best_of"] = (
            "Choose the aggregate subjects or how many best subjects count."
        )
    if data.show_aggregate and any(b.points is None for b in data.bands):
        errors["bands"] = errors.get("bands") or (
            "Every band needs points when the scale shows an aggregate."
        )
    if errors:
        from .sheet import refuse

        raise refuse(errors)
    return levels, subjects


def _band_text(grade, min_score, meaning, points) -> str:
    parts = [f"{grade} from {fmt_mark(min_score)}"]
    if meaning:
        parts.append(meaning)
    if points is not None:
        parts.append(f"{fmt_mark(points)} pts")
    return ", ".join(parts)


def _apply_scale(
    db: Session,
    scale: ExmGradingScale,
    data: ScaleIn,
    levels,
    subjects,
    *,
    company_id: UUID,
) -> list[str]:
    changes: list[str] = []
    old_bands = {Decimal(b.min_score): b for b in scale.bands}
    new_bands = {b.min_score: b for b in data.bands}
    # Removals first, then renames through a temporary grade, then the final
    # grades and new bands: a grade may move from one band to another in one
    # save without tripping the unique (scale, grade) index on the way.
    for min_score, band in list(old_bands.items()):
        if min_score not in new_bands:
            changes.append(
                "Removed band "
                + _band_text(
                    band.grade, band.min_score, band.interpretation, band.points
                )
            )
            scale.bands.remove(band)
    safe_flush(db)
    edits = []
    for i, (min_score, band_in) in enumerate(new_bands.items()):
        current = old_bands.get(min_score)
        if current is None:
            continue
        old = (
            current.grade,
            current.interpretation,
            Decimal(current.points) if current.points is not None else None,
        )
        new = (band_in.grade, band_in.interpretation, band_in.points)
        if old != new:
            changes.append(
                "Band "
                + _band_text(
                    current.grade,
                    current.min_score,
                    current.interpretation,
                    current.points,
                )
                + " → "
                + _band_text(
                    band_in.grade,
                    band_in.min_score,
                    band_in.interpretation,
                    band_in.points,
                )
            )
            edits.append((current, new))
            current.grade = f"~{i}"
    safe_flush(db)
    for current, new in edits:
        current.grade, current.interpretation, current.points = new
    for min_score, band_in in new_bands.items():
        if min_score in old_bands:
            continue
        scale.bands.append(
            ExmGradeBand(
                company_id=company_id,
                grade=band_in.grade,
                min_score=band_in.min_score,
                interpretation=band_in.interpretation,
                points=band_in.points,
            )
        )
        changes.append(
            "Added band "
            + _band_text(
                band_in.grade,
                band_in.min_score,
                band_in.interpretation,
                band_in.points,
            )
        )
    safe_flush(db)

    old_levels = {link.grade_level_id: link for link in scale.grade_level_links}
    new_level_ids = {g.id for g in levels}
    for gid, link in list(old_levels.items()):
        if gid not in new_level_ids:
            changes.append(f"Grade level removed: {link.grade_level.name}")
            scale.grade_level_links.remove(link)
    for g in levels:
        if g.id not in old_levels:
            scale.grade_level_links.append(
                ExmScaleGradeLevel(company_id=company_id, grade_level_id=g.id)
            )
            changes.append(f"Grade level added: {g.name}")

    old_subjects = {s.id for s in scale.aggregate_subjects}
    if old_subjects != {s.id for s in subjects}:
        before = ", ".join(s.name for s in scale.aggregate_subjects) or "none"
        after = ", ".join(s.name for s in subjects) or "none"
        changes.append(f"Aggregate subjects: {before} → {after}")
        scale.aggregate_subjects = subjects

    scale.name = normalize_name(data.name)
    scale.description = data.description
    scale.show_aggregate = data.show_aggregate
    scale.aggregate_best_of = data.aggregate_best_of
    return changes


def _set_default(
    db: Session, scale: ExmGradingScale, data: ScaleIn, company_id
) -> str | None:
    settings = get_settings_row(db, company_id)
    if data.is_default and settings.default_scale_id != scale.id:
        settings.default_scale_id = scale.id
        return "Made the school's default scale"
    if not data.is_default and settings.default_scale_id == scale.id:
        raise field_error(
            "is_default",
            "This is the school's default scale. Make another scale the default "
            "instead.",
        )
    return None


def create_scale(
    db: Session, data: ScaleIn, *, company_id: UUID, actor_id: UUID | None
) -> ScaleOut:
    get_settings_row(db, company_id)
    levels, subjects = _check_scale(db, data, company_id=company_id)
    scale = ExmGradingScale(company_id=company_id, name=normalize_name(data.name))
    db.add(scale)
    _apply_scale(db, scale, data, levels, subjects, company_id=company_id)
    safe_flush(db)
    made_default = _set_default(db, scale, data, company_id)
    safe_flush(db)
    bands = ", ".join(
        _band_text(b.grade, b.min_score, b.interpretation, b.points)
        for b in sorted(data.bands, key=lambda b: b.min_score, reverse=True)
    )
    body = f"Grading scale created with bands: {bands}."
    if made_default:
        body += f"\n{made_default}."
    post_note(
        db,
        res_model=ExmGradingScale.__chatter_model__,
        res_id=scale.id,
        company_id=company_id,
        actor_id=actor_id,
        body=body,
    )
    db.refresh(scale)
    return get_scale(db, scale.id, company_id=company_id)


def update_scale(
    db: Session,
    scale_id: UUID,
    data: ScaleIn,
    *,
    company_id: UUID,
    actor_id: UUID | None,
) -> ScaleOut:
    scale = get_or_404(
        db, ExmGradingScale, scale_id, company_id=company_id, label="Grading scale"
    )
    levels, subjects = _check_scale(
        db, data, company_id=company_id, exclude_id=scale.id
    )
    made_default = _set_default(db, scale, data, company_id)
    # Bands are matched by their lowest score (see _apply_scale).
    changes = _apply_scale(db, scale, data, levels, subjects, company_id=company_id)
    if made_default:
        changes.append(made_default)
    safe_flush(db)
    if changes:
        post_note(
            db,
            res_model=ExmGradingScale.__chatter_model__,
            res_id=scale.id,
            company_id=company_id,
            actor_id=actor_id,
            body="Grading scale changed:\n" + "\n".join(changes),
        )
    else:
        safe_commit(db)
    db.expire_all()
    return get_scale(db, scale.id, company_id=company_id)


def delete_scale(db: Session, scale_id: UUID, *, company_id: UUID) -> None:
    settings = get_settings_row(db, company_id)
    scale = get_or_404(
        db, ExmGradingScale, scale_id, company_id=company_id, label="Grading scale"
    )
    if settings.default_scale_id == scale.id:
        raise conflict(
            f"{scale.name} is the school's default scale and can't be deleted. "
            "Make another scale the default first."
        )
    db.delete(scale)
    safe_commit(db)


# ── Comment bank ──────────────────────────────────────────────────────────────


def _template_out(row: ExmCommentTemplate) -> CommentTemplateOut:
    return CommentTemplateOut(
        id=row.id,
        kind=row.kind,
        min_average=float(row.min_average),
        max_average=float(row.max_average),
        body=row.body,
        is_active=row.is_active,
    )


def list_templates(
    db: Session,
    *,
    company_id: UUID,
    kind: CommentKind | None = None,
    include_inactive: bool = False,
) -> list[CommentTemplateOut]:
    get_settings_row(db, company_id)
    q = db.query(ExmCommentTemplate).filter(ExmCommentTemplate.company_id == company_id)
    if kind is not None:
        q = q.filter(ExmCommentTemplate.kind == kind)
    if not include_inactive:
        q = q.filter(ExmCommentTemplate.is_active.is_(True))
    rows = q.order_by(
        ExmCommentTemplate.kind,
        ExmCommentTemplate.min_average.desc(),
        ExmCommentTemplate.created_at,
        ExmCommentTemplate.id,
    ).all()
    return [_template_out(r) for r in rows]


def create_template(
    db: Session, data: CommentTemplateIn, *, company_id: UUID
) -> CommentTemplateOut:
    get_settings_row(db, company_id)
    row = ExmCommentTemplate(company_id=company_id, **data.model_dump())
    db.add(row)
    safe_commit(db)
    db.refresh(row)
    return _template_out(row)


def update_template(
    db: Session, template_id: UUID, data: CommentTemplatePatch, *, company_id: UUID
) -> CommentTemplateOut:
    row = get_or_404(
        db, ExmCommentTemplate, template_id, company_id=company_id, label="Comment"
    )
    patch = data.model_dump(exclude_unset=True)
    for key, value in patch.items():
        if value is None:
            raise field_error(key, f"{key.replace('_', ' ').capitalize()} is required.")
    low = patch.get("min_average", Decimal(row.min_average))
    high = patch.get("max_average", Decimal(row.max_average))
    if high < low:
        raise field_error(
            "max_average", "Highest average must be at least the lowest average."
        )
    for key, value in patch.items():
        setattr(row, key, value)
    safe_commit(db)
    db.refresh(row)
    return _template_out(row)


def delete_template(db: Session, template_id: UUID, *, company_id: UUID) -> None:
    row = get_or_404(
        db, ExmCommentTemplate, template_id, company_id=company_id, label="Comment"
    )
    db.delete(row)
    safe_commit(db)
