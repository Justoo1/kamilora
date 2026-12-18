"""Fill in grade levels, programmes (with their subjects) and closures from
the ready-made Ghanaian lists in ``ghana_presets``.

Each list has a catalog (what would be added, what is already there, what
can't be, and what fits the school) and a populate step that adds the items
the person ticked. Populating only ever adds: a row already there is skipped
and named, nothing is changed or deleted. What fits the school comes from the
school type and grade level names, read the same way as for periods
(``period_presets.detect``).
"""

from datetime import date
from uuid import UUID

from sqlalchemy.orm import Session

from core.db import safe_commit
from core.validators import field_error, name_key

from ..models import (
    SchAcademicYear,
    SchClosure,
    SchGradeLevel,
    SchProgramme,
    SchSettings,
    SchSubject,
    SchTerm,
)
from ..schemas import (
    PresetCatalog,
    PresetGroupOut,
    PresetItemOut,
    PresetPopulate,
    PresetPopulateResult,
    PresetSkipped,
    Ref,
)
from . import ghana_presets as gh
from . import period_presets
from .closures import _mark_terms_changed, closure_refusal
from .common import closure_span, current_year, day_label, get_or_404


def school_facts(db: Session, company_id: UUID) -> tuple[str | None, list[str]]:
    """The school type and the active grade level names, in order."""
    school_type = (
        db.query(SchSettings.school_type)
        .filter(SchSettings.company_id == company_id)
        .scalar()
    )
    names = [
        name
        for (name,) in db.query(SchGradeLevel.name)
        .filter(
            SchGradeLevel.company_id == company_id,
            SchGradeLevel.is_active.is_(True),
        )
        .order_by(SchGradeLevel.sequence, SchGradeLevel.name)
        .all()
    ]
    return school_type, names


def _catalog(
    groups: list[PresetGroupOut],
    found: period_presets.Detection,
    academic_year: Ref | None = None,
) -> PresetCatalog:
    return PresetCatalog(
        groups=groups,
        detected_levels=list(found.levels),
        reason=found.reason,
        academic_year=academic_year,
    )


def _result(created: list[str], skipped: list[PresetSkipped]) -> PresetPopulateResult:
    return PresetPopulateResult(created=created, skipped=skipped)


# ── Grade levels ──────────────────────────────────────────────────────────────


def grade_level_presets(db: Session, *, company_id: UUID) -> PresetCatalog:
    school_type, names = school_facts(db, company_id)
    found = period_presets.detect(school_type, names)
    taken = {
        name_key(n)
        for (n,) in db.query(SchGradeLevel.name)
        .filter(SchGradeLevel.company_id == company_id)
        .all()
    }
    nursery = gh.mentions_nursery(school_type)
    groups = []
    for g in gh.GRADE_GROUPS:
        fits = (g.level in found.levels) if g.level else nursery
        items = []
        for name in g.names:
            exists = name_key(name) in taken
            items.append(
                PresetItemOut(
                    key=name,
                    label=name,
                    status="exists" if exists else "new",
                    reason="Already in the list." if exists else None,
                    suggested=fits and not exists,
                )
            )
        groups.append(
            PresetGroupOut(
                key=g.key, label=g.label, description=g.description, items=items
            )
        )
    return _catalog(groups, found)


def populate_grade_levels(
    db: Session, data: PresetPopulate, *, company_id: UUID
) -> PresetPopulateResult:
    catalog = grade_level_presets(db, company_id=company_id)
    items = _picked(catalog, data.items)
    created, skipped = [], []
    new = [i for i in items if i.status == "new"]
    places = _place_levels(db, company_id, [i.key for i in new])
    for item in items:
        if item.status != "new":
            skipped.append(PresetSkipped(label=item.label, reason=item.reason or ""))
            continue
        sequence = places[item.key]
        if isinstance(sequence, str):
            skipped.append(PresetSkipped(label=item.label, reason=sequence))
            continue
        db.add(
            SchGradeLevel(
                company_id=company_id,
                name=item.key,
                sequence=sequence,
                is_active=True,
            )
        )
        created.append(item.label)
    safe_commit(db)
    return _result(created, skipped)


def _place_levels(
    db: Session, company_id: UUID, names: list[str]
) -> dict[str, int | str]:
    """An order number for each new level, between the school's own levels
    either side of it in the usual order (Creche … SHS 3), never one an active
    level already has: promotion goes to the next active level by order, so
    a level numbered from a fixed table could land in the middle of the
    school's own numbering. A level with no free number between its
    neighbours gets the reason instead."""
    canon = [n for g in gh.GRADE_GROUPS for n in g.names]
    rows = (
        db.query(SchGradeLevel.name, SchGradeLevel.sequence)
        .filter(
            SchGradeLevel.company_id == company_id, SchGradeLevel.is_active.is_(True)
        )
        .all()
    )
    taken = {int(seq) for _, seq in rows}
    known = {name_key(str(n)): int(seq) for n, seq in rows}
    wanted = set(names)
    out: dict[str, int | str] = {}
    for i, name in enumerate(canon):
        if name not in wanted:
            continue
        below = next(
            (
                (c, known[name_key(c)])
                for c in reversed(canon[:i])
                if name_key(c) in known
            ),
            None,
        )
        above = next(
            ((c, known[name_key(c)]) for c in canon[i + 1 :] if name_key(c) in known),
            None,
        )
        lo = below[1] + 1 if below else 0
        hi = above[1] - 1 if above else 9999
        if below and above:
            preferred = (below[1] + above[1]) // 2
        elif below:
            preferred = below[1] + 10
        elif above:
            preferred = above[1] - 10
        else:
            preferred = gh.GRADE_SEQUENCE[name]
        free = [n for n in range(lo, hi + 1) if n not in taken] if lo <= hi else []
        if not free:
            out[name] = (
                f"No free order number between {below[0] if below else 'the start'} "
                f"and {above[0] if above else 'the end'}: renumber the grade levels "
                "to leave a gap, then try again."
            )
            continue
        sequence = min(free, key=lambda n: (abs(n - preferred), n))
        out[name] = sequence
        taken.add(sequence)
        known[name_key(name)] = sequence
    return out


def _picked(catalog: PresetCatalog, keys: list[str]) -> list[PresetItemOut]:
    """The catalog's items named in ``keys``, in catalog order. A key the
    catalog doesn't have is refused: the list changed, or it was made up."""
    by_key = {i.key: i for g in catalog.groups for i in g.items}
    unknown = [k for k in keys if k not in by_key]
    if unknown:
        raise field_error(
            "items",
            f"Not in the ready-made list: {', '.join(unknown[:5])}. Reload and try again.",
        )
    wanted = set(keys)
    return [i for g in catalog.groups for i in g.items if i.key in wanted]


# ── Programmes ────────────────────────────────────────────────────────────────


def programme_presets(db: Session, *, company_id: UUID) -> PresetCatalog:
    school_type, names = school_facts(db, company_id)
    found = period_presets.detect(school_type, names)
    progs = db.query(SchProgramme).filter(SchProgramme.company_id == company_id).all()
    by_code = {str(p.code).upper(): p for p in progs}
    by_name = {name_key(str(p.name)): p for p in progs}
    subjects = {
        name_key(str(n))
        for (n,) in db.query(SchSubject.name)
        .filter(SchSubject.company_id == company_id)
        .all()
    }

    def item(p: gh.Programme) -> PresetItemOut:
        names_ = [gh.S[c].name for c in p.subjects]
        fresh = sum(1 for n in names_ if name_key(n) not in subjects)
        detail = f"{len(names_)} subjects: {', '.join(names_)}."
        if fresh:
            detail += (
                f" Adds {fresh} subject{'s' if fresh != 1 else ''} not in the list yet."
            )
        holder = by_name.get(name_key(p.name))
        if holder is not None:
            status, reason = "exists", "Already in the list."
        elif p.code in by_code:
            status = "blocked"
            reason = f"Code {p.code} is already used by {by_code[p.code].name}."
        else:
            status, reason = "new", None
        return PresetItemOut(
            key=p.code,
            label=p.name,
            detail=detail,
            status=status,
            reason=reason,
            suggested=status == "new" and p.level in found.levels,
        )

    basic = [p for p in gh.PROGRAMMES if p.level != "shs"]
    shs = [p for p in gh.PROGRAMMES if p.level == "shs"]
    groups = [
        PresetGroupOut(
            key="basic",
            label="Basic school (KG to JHS)",
            description="The 2019 standards-based curriculum and the JHS Common Core "
            "Programme (NaCCA).",
            items=[item(p) for p in basic],
        ),
        PresetGroupOut(
            key="shs",
            label="Senior High School",
            description="Each with the four core subjects (English Language, "
            "Mathematics, General Science, Social Studies) and its electives.",
            items=[item(p) for p in shs],
        ),
    ]
    return _catalog(groups, found)


def _free_code(code: str, used: set[str]) -> str:
    if code not in used:
        return code
    n = 2
    while f"{code}{n}" in used:
        n += 1
    return f"{code}{n}"


def populate_programmes(
    db: Session, data: PresetPopulate, *, company_id: UUID
) -> PresetPopulateResult:
    """Add the ticked programmes. Each subject is the school's own subject of
    that name when it has one; otherwise it is added (core, active), under
    the preset's code or, if another subject holds that code, the code with a
    number after it."""
    catalog = programme_presets(db, company_id=company_id)
    items = _picked(catalog, data.items)
    existing = db.query(SchSubject).filter(SchSubject.company_id == company_id).all()
    by_name: dict[str | None, SchSubject] = {name_key(str(s.name)): s for s in existing}
    codes = {str(s.code).upper() for s in existing}
    preset = {p.code: p for p in gh.PROGRAMMES}
    created, skipped = [], []
    for item in items:
        if item.status != "new":
            skipped.append(PresetSkipped(label=item.label, reason=item.reason or ""))
            continue
        p = preset[item.key]
        linked: list[SchSubject] = []
        for code in p.subjects:
            spec = gh.S[code]
            subject = by_name.get(name_key(spec.name))
            if subject is None:
                subject = SchSubject(
                    company_id=company_id,
                    name=spec.name,
                    code=_free_code(spec.code, codes),
                    is_core=True,
                    is_active=True,
                )
                db.add(subject)
                by_name[name_key(spec.name)] = subject
                codes.add(str(subject.code))
            linked.append(subject)
        programme = SchProgramme(
            company_id=company_id,
            name=p.name,
            code=p.code,
            department=p.department,
            description=p.description,
            is_active=True,
        )
        programme.subjects = linked
        db.add(programme)
        created.append(p.name)
    safe_commit(db)
    return _result(created, skipped)


# ── Closures ──────────────────────────────────────────────────────────────────


def _year_for(
    db: Session, company_id: UUID, year_id: UUID | None
) -> SchAcademicYear | None:
    if year_id is not None:
        return get_or_404(
            db, SchAcademicYear, year_id, company_id=company_id, label="Academic year"
        )
    year = current_year(db, company_id)
    if year is None:
        year = (
            db.query(SchAcademicYear)
            .filter(SchAcademicYear.company_id == company_id)
            .order_by(SchAcademicYear.start_date.desc())
            .first()
        )
    return year


def _short(d: date) -> str:
    return f"{d.strftime('%a')} {day_label(d)}"


def _closure_specs(
    year: SchAcademicYear, levels: tuple[str, ...]
) -> list[tuple[str, str, date, date, str | None, str, bool]]:
    """(group, name, start, end, note, detail, fits) for the year."""
    start, end = year.start_date, year.end_date
    out = []
    for h in gh.public_holidays(start, end):
        detail, note = _short(h.observed), h.note
        if h.observed != h.day:
            # Said once, in the note (it is also kept on the closure).
            moved = f"Falls on {_short(h.day)}; observed the next weekday."
            note = f"{moved} {note}" if note else moved
        out.append(("holidays", h.name, h.observed, h.observed, note, detail, True))
    basic = bool({"primary", "jhs"} & set(levels))
    for b in gh.GES_BREAKS:
        if start <= b.start and b.end <= end:
            fits = basic if b.level == "basic" else "shs" in levels
            out.append(
                (
                    "ges",
                    b.name,
                    b.start,
                    b.end,
                    b.note,
                    closure_span(b.start, b.end),
                    fits,
                )
            )
    return out


def closure_presets(
    db: Session, *, company_id: UUID, academic_year_id: UUID | None = None
) -> PresetCatalog:
    school_type, names = school_facts(db, company_id)
    found = period_presets.detect(school_type, names)
    year = _year_for(db, company_id, academic_year_id)
    if year is None:
        return _catalog([], found)
    terms = (
        db.query(SchTerm.start_date, SchTerm.end_date)
        .filter(SchTerm.academic_year_id == year.id)
        .all()
    )
    closures = (
        db.query(SchClosure)
        .filter(
            SchClosure.company_id == company_id,
            SchClosure.start_date <= year.end_date,
            SchClosure.end_date >= year.start_date,
        )
        .all()
    )
    added: list[tuple[str, date, date]] = []  # earlier items of this list
    groups: dict[str, list[PresetItemOut]] = {"holidays": [], "ges": []}
    for group, name, start, end, note, detail, fits in _closure_specs(
        year, found.levels
    ):
        key = f"{name}|{start.isoformat()}"
        same = next(
            (
                c
                for c in closures
                if name_key(str(c.name)) == name_key(name)
                and c.start_date <= start
                and c.end_date >= end
            ),
            None,
        )
        clash = next(
            (c for c in closures if c.start_date <= end and c.end_date >= start), None
        )
        twin = next((n for n, a, b in added if a <= end and b >= start), None)
        status, reason = "new", None
        if same is not None:
            status, reason = "exists", "Already in the list."
        elif clash is not None:
            status = "blocked"
            reason = (
                f"Overlaps {clash.name} "
                f"({closure_span(clash.start_date, clash.end_date)})."
            )
        elif twin is not None:
            status, reason = "blocked", f"Same day as {twin}."
        else:
            refusal = closure_refusal(db, company_id, start, end)
            if refusal:
                status, reason = "blocked", refusal
        if status == "new":
            added.append((name, start, end))
        in_term = not terms or any(a <= end and b >= start for a, b in terms)
        if status == "new" and not in_term:
            detail += ". Falls outside the terms."
        groups[group].append(
            PresetItemOut(
                key=key,
                label=name,
                detail=detail,
                status=status,
                reason=reason,
                note=note,
                suggested=status == "new" and fits and in_term,
                start=start,
                end=end,
                outside_terms=status == "new" and not in_term,
            )
        )
    out = [
        PresetGroupOut(
            key="holidays",
            label="Public holidays",
            description="Ghana's statutory public holidays in this academic year.",
            items=groups["holidays"],
        )
    ]
    if groups["ges"]:
        out.append(
            PresetGroupOut(
                key="ges",
                label="GES calendar",
                description="Breaks GES has published for this year.",
                items=groups["ges"],
            )
        )
    return _catalog(out, found, Ref(id=year.id, name=year.name))


def populate_closures(
    db: Session, data: PresetPopulate, *, company_id: UUID
) -> PresetPopulateResult:
    catalog = closure_presets(
        db, company_id=company_id, academic_year_id=data.academic_year_id
    )
    if catalog.academic_year is None:
        raise field_error(
            "academic_year_id", "Add an academic year first: the dates come from it."
        )
    items = _picked(catalog, data.items)
    created, skipped, ranges = [], [], []
    for item in items:
        if item.status != "new":
            skipped.append(PresetSkipped(label=item.label, reason=item.reason or ""))
            continue
        name, first = item.key.split("|")
        start = date.fromisoformat(first)
        end = next(
            (b.end for b in gh.GES_BREAKS if b.name == name and b.start == start), start
        )
        db.add(
            SchClosure(
                company_id=company_id,
                name=name,
                start_date=start,
                end_date=end,
                note=item.note,
            )
        )
        ranges.append((start, end))
        created.append(item.label)
    _mark_terms_changed(db, company_id, *ranges)
    safe_commit(db)
    return _result(created, skipped)
