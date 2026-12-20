"""Study planner configuration (phase 2): kinds of work and holidays.

* A kind of work is the procedure library's ``skill`` ("Dosing", "Blood
  collection"...). Each maps to the Facility Task Type that does it: that is
  what a generated schedule is booked as. Until a company maps one, a Task Type
  whose HR Training Skill has the same name is suggested.
* Holidays and closure days keep necropsies off them (the working-day rule).
"""

from __future__ import annotations

from datetime import date
from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from core.config import config
from core.db import safe_commit
from core.validators import company_today, field_error, normalize_name

from ..models import FacilityTaskType, Room, RoomType
from .design import library_for, set_library_kind
from .events import HOUSING_ROLE, RESTRAINT_ROLE, role_of
from .models import (
    PLANNER_DEFAULTS,
    FacilityHoliday,
    FacilityPlannerSettings,
    FacilityRoomTaskType,
    FacilityWorkKind,
)

SKILL_MAX = 64
HOLIDAY_NAME_MAX = 120
#: A Task Type made from an HR Training Skill starts at this many minutes
#: (Facility → Configuration → Task Types changes it).
DEFAULT_TASK_MINUTES = 30

#: Dosing by route (2026-12-01): a study's dose tasks are booked as the
#: Task Type of "Dosing (<route>)" for its groups' route, when that is mapped,
#: else as "Dosing". Keys are the design reader's route methods.
DOSE_ROUTES: dict[str, tuple[str, tuple[str, ...]]] = {
    "gavage": ("Oral gavage", ("gavage", "po")),
    "tablet": ("Oral tablet or capsule", ("tablet", "capsule")),
    "capsule": ("Oral tablet or capsule", ("tablet", "capsule")),
    "sc": ("SC", ("sc", "subcutaneous")),
    "im": ("IM", ("im", "intramuscular")),
    "iv_bolus": ("IV bolus", ("iv bolus", "bolus")),
    "iv_infusion": ("IV infusion", ("infusion",)),
    "ip": ("IP", ("ip", "intraperitoneal")),
    "ia": ("Intra-articular", ("intra-articular",)),
    "topical": ("Dermal", ("dermal", "topical")),
    "inhalation": ("Inhalation", ("inhalation",)),
    "diet": ("In the diet", ("diet",)),
}
DOSING = "Dosing"


def dose_route_kind(method: str) -> str | None:
    route = DOSE_ROUTES.get((method or "").strip().lower())
    return f"{DOSING} ({route[0]})" if route else None


ROUTE_KINDS = {f"{DOSING} ({label})": words for label, words in DOSE_ROUTES.values()}


# ── Kinds of work ───────────────────────────────────────────────────────────


def _task_type_names(db: Session, company_id: UUID) -> dict[UUID, str]:
    from api.v1.hr.models import TrainingSkill

    rows = (
        db.query(FacilityTaskType.id, TrainingSkill.name)
        .join(TrainingSkill, TrainingSkill.id == FacilityTaskType.skill_id)
        .filter(
            FacilityTaskType.company_id == company_id,
            FacilityTaskType.is_active.is_(True),
        )
        .all()
    )
    return {tid: name for tid, name in rows}


def _rows(db: Session, company_id: UUID) -> dict[str, FacilityWorkKind]:
    return {
        r.skill.lower(): r
        for r in db.query(FacilityWorkKind)
        .filter(FacilityWorkKind.company_id == company_id)
        .all()
    }


def _hr_skills(db: Session, company_id: UUID) -> dict[UUID, str]:
    from api.v1.hr.models import TrainingSkill

    return {
        i: n
        for i, n in db.query(TrainingSkill.id, TrainingSkill.name).filter(
            TrainingSkill.company_id == company_id
        )
    }


def _words(name: str) -> str:
    return (
        " "
        + " ".join("".join(c if c.isalnum() else " " for c in name.lower()).split())
        + " "
    )


def _suggest_skill(kind: str, skills: dict[UUID, str]) -> UUID | None:
    """The HR Training Skill a kind of work most likely is: one of the same
    name, or for a dosing route a "Dose ..." skill naming that route."""
    exact = [i for i, n in skills.items() if n.strip().lower() == kind.strip().lower()]
    if exact:
        return exact[0]
    words = ROUTE_KINDS.get(kind)
    if not words:
        return None
    hits = sorted(
        (n, i)
        for i, n in skills.items()
        if any(w in _words(n) for w in (" dose ", " dosing "))
        and any(f" {w} " in _words(n) for w in words)
    )
    return hits[0][1] if hits else None


def work_kind_map(db: Session, company_id: UUID) -> dict[str, dict[str, Any]]:
    """{skill (lower case): {"task_type_id", "default_room_id", ...}} for every
    kind of work the library names, plus the dosing routes. ``task_type_id``
    is the saved choice, else the suggestion: the Task Type of the HR Training
    Skill of the same name (or, for a route, a "Dose ..." skill naming it)."""
    names = _task_type_names(db, company_id)
    by_name = {n.strip().lower(): tid for tid, n in names.items()}
    skills = _hr_skills(db, company_id)
    tt_of_skill = {
        sid: tid
        for tid, sid in db.query(FacilityTaskType.id, FacilityTaskType.skill_id).filter(
            FacilityTaskType.company_id == company_id,
            FacilityTaskType.is_active.is_(True),
        )
    }
    rows = _rows(db, company_id)
    in_library = {
        e.skill.strip() for e in library_for(db, company_id).entries if role_of(e.skill)
    }
    kinds = set(in_library)
    # Housing rooms and restrainers are planned too, though no procedure names them.
    kinds |= {HOUSING_ROLE, RESTRAINT_ROLE}
    kinds |= set(ROUTE_KINDS)
    built_in = {k.lower() for k in kinds}
    kinds |= {r.skill for r in rows.values()}
    out: dict[str, dict[str, Any]] = {}
    for kind in kinds:
        row = rows.get(kind.lower())
        suggested_skill = _suggest_skill(kind, skills)
        suggested = by_name.get(kind.lower()) or (
            tt_of_skill.get(suggested_skill) if suggested_skill else None
        )
        if row is not None:
            # A saved row wins, even one that maps to nothing on purpose; a
            # Task Type made inactive since counts as not mapped.
            chosen = row.task_type_id if row.task_type_id in names else None
        else:
            chosen = suggested
        out[kind.lower()] = {
            "skill": kind,
            "task_type_id": chosen,
            "saved": row is not None,
            "suggested_task_type_id": suggested,
            "suggested_skill_id": suggested_skill,
            "suggested_skill_name": skills.get(suggested_skill)
            if suggested_skill
            else None,
            "route": kind in ROUTE_KINDS,
            # Made by a user on Kinds of Work, and no procedure names it.
            "custom": kind.lower() not in built_in,
            "default_room_id": row.default_room_id if row else None,
            # Restraint is always "no training needed": anyone in the technical pool.
            "no_training": bool(row and row.no_training) or kind == RESTRAINT_ROLE,
            "any_species": bool(row and row.any_species),
        }
    return out


def list_work_kinds(db: Session, company_id: UUID) -> list[dict[str, Any]]:
    names = _task_type_names(db, company_id)
    rooms = {
        r.id: r.name
        for r in db.query(Room.id, Room.name)
        .filter(Room.company_id == company_id)
        .all()
    }
    used: dict[str, list[str]] = {}
    for e in library_for(db, company_id).entries:
        if e.skill.strip():
            used.setdefault(e.skill.strip().lower(), []).append(e.name)
    skill_of = {
        tid: sid
        for tid, sid in db.query(FacilityTaskType.id, FacilityTaskType.skill_id).filter(
            FacilityTaskType.company_id == company_id
        )
    }
    out = []
    for key, k in sorted(work_kind_map(db, company_id).items()):
        out.append(
            {
                "skill": k["skill"],
                "task_type_id": k["task_type_id"],
                "task_type_name": names.get(k["task_type_id"])
                if k["task_type_id"]
                else None,
                "training_skill_id": skill_of.get(k["task_type_id"])
                if k["task_type_id"]
                else None,
                "saved": k["saved"],
                "suggested": bool(
                    not k["saved"]
                    and k["task_type_id"]
                    and k["task_type_id"] == k["suggested_task_type_id"]
                ),
                "default_room_id": k["default_room_id"],
                "default_room_name": rooms.get(k["default_room_id"])
                if k["default_room_id"]
                else None,
                "suggested_skill_id": k["suggested_skill_id"],
                "suggested_skill_name": k["suggested_skill_name"],
                "route": k["route"],
                "custom": k["custom"],
                "procedures": sorted(used.get(key, []))
                if not k["route"]
                else sorted(used.get(DOSING.lower(), [])),
                "no_training": k["no_training"],
                "any_species": k["any_species"],
                "fixed_no_training": k["skill"] == RESTRAINT_ROLE,
            }
        )
    return out


def save_work_kind(
    db: Session,
    company_id: UUID,
    user_id: UUID,
    *,
    skill: str,
    task_type_id: UUID | None,
    default_room_id: UUID | None,
    no_training: bool = False,
    any_species: bool = False,
    training_skill_id: UUID | None = None,
    commit: bool = True,
) -> dict[str, Any] | None:
    """Save a kind of work. ``training_skill_id`` (an HR Training Skill) is
    the usual way: its Task Type is made, at DEFAULT_TASK_MINUTES, when it has
    none yet."""
    skill = (skill or "").strip()
    if training_skill_id is not None:
        task_type_id = ensure_task_type(db, company_id, training_skill_id)
    if not skill:
        raise field_error("skill", "Kind of work is required.")
    if len(skill) > SKILL_MAX:
        raise field_error(
            "skill", f"Kind of work must be {SKILL_MAX} characters or fewer."
        )
    if task_type_id is not None:
        tt = (
            db.query(FacilityTaskType)
            .filter(
                FacilityTaskType.id == task_type_id,
                FacilityTaskType.company_id == company_id,
            )
            .first()
        )
        if tt is None or not tt.is_active:
            raise field_error("task_type_id", "Choose an active Task Type.")
    if default_room_id is not None:
        room = (
            db.query(Room)
            .filter(Room.id == default_room_id, Room.company_id == company_id)
            .first()
        )
        if room is None or not room.is_active:
            raise field_error("default_room_id", "Choose an active room.")
    row = _rows(db, company_id).get(skill.lower())
    if row is None:
        row = FacilityWorkKind(company_id=company_id, skill=skill)
        db.add(row)
    row.task_type_id = task_type_id
    row.default_room_id = default_room_id
    row.no_training = no_training or skill == RESTRAINT_ROLE
    row.any_species = any_species
    row.updated_by_id = user_id
    if not commit:
        return None
    safe_commit(db)
    return next(
        k
        for k in list_work_kinds(db, company_id)
        if k["skill"].lower() == skill.lower()
    )


def create_work_kind(
    db: Session,
    company_id: UUID,
    user_id: UUID,
    *,
    skill: str,
    training_skill_id: UUID | None,
    default_room_id: UUID | None,
    no_training: bool,
    any_species: bool,
    procedure_keys: list[str] | None = None,
) -> dict[str, Any]:
    """A kind of work made by hand. ``procedure_keys`` moves those procedures
    of the Procedure Library to it (each procedure has one kind of work);
    without them it is used once the library names it."""
    name = normalize_name(skill or "")
    if not name:
        raise field_error("skill", "Name is required.")
    if name.lower() in work_kind_map(db, company_id):
        raise field_error("skill", f"A kind of work named '{name}' already exists.")
    if procedure_keys:
        set_library_kind(db, company_id, user_id, procedure_keys, name)
    out = save_work_kind(
        db,
        company_id,
        user_id,
        skill=name,
        task_type_id=None,
        default_room_id=default_room_id,
        no_training=no_training,
        any_species=any_species,
        training_skill_id=training_skill_id,
    )
    assert out is not None
    return out


def delete_work_kinds(db: Session, company_id: UUID, skills: list[str]) -> int:
    """Delete kinds of work made by hand. One a procedure names, or one the
    planner always has (a dosing route, housing, restraint), can't go."""
    kinds = work_kind_map(db, company_id)
    rows = _rows(db, company_id)
    gone = 0
    for skill in skills:
        k = kinds.get((skill or "").strip().lower())
        if k is None or k["skill"].lower() not in rows:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND, detail=f"No kind of work named '{skill}'."
            )
        if not k["custom"]:
            raise field_error(
                "skills",
                f"'{k['skill']}' is used by the Procedure Library or the planner itself and can't be deleted. "
                "Move its procedures to another kind of work in the Procedure Library first.",
            )
        db.delete(rows[k["skill"].lower()])
        gone += 1
    safe_commit(db)
    return gone


def ensure_task_type(db: Session, company_id: UUID, skill_id: UUID) -> UUID:
    """The Facility Task Type of an HR Training Skill, made (or switched back
    on) when needed."""
    if skill_id not in _hr_skills(db, company_id):
        raise field_error("training_skill_id", "Choose a Training Skill from HR.")
    tt = (
        db.query(FacilityTaskType)
        .filter(
            FacilityTaskType.company_id == company_id,
            FacilityTaskType.skill_id == skill_id,
        )
        .first()
    )
    if tt is None:
        tt = FacilityTaskType(
            company_id=company_id,
            skill_id=skill_id,
            default_duration_minutes=DEFAULT_TASK_MINUTES,
            is_active=True,
        )
        db.add(tt)
        db.flush()
    elif not tt.is_active:
        tt.is_active = True
    return tt.id


def use_suggestions(db: Session, company_id: UUID, user_id: UUID) -> dict[str, int]:
    """Save every kind of work not set yet that has a suggested Training Skill."""
    n = 0
    for k in work_kind_map(db, company_id).values():
        if k["saved"] or not k["suggested_skill_id"]:
            continue
        save_work_kind(
            db,
            company_id,
            user_id,
            skill=k["skill"],
            task_type_id=None,
            default_room_id=None,
            no_training=k["no_training"],
            training_skill_id=k["suggested_skill_id"],
            commit=False,
        )
        n += 1
    safe_commit(db)
    return {"saved": n}


# ── Holidays ────────────────────────────────────────────────────────────────


def holidays_for(db: Session, company_id: UUID) -> dict[date, str]:
    return {
        h.day: h.name
        for h in db.query(FacilityHoliday)
        .filter(FacilityHoliday.company_id == company_id)
        .all()
    }


def _holiday_out(h: FacilityHoliday) -> dict[str, Any]:
    return {"id": h.id, "day": h.day, "name": h.name}


def list_holidays(db: Session, company_id: UUID) -> list[dict[str, Any]]:
    rows = (
        db.query(FacilityHoliday)
        .filter(FacilityHoliday.company_id == company_id)
        .order_by(FacilityHoliday.day, FacilityHoliday.id)
        .all()
    )
    return [_holiday_out(h) for h in rows]


def _clean_name(name: str | None) -> str:
    name = normalize_name(name or "")
    if not name:
        raise field_error("name", "Name is required.")
    if len(name) > HOLIDAY_NAME_MAX:
        raise field_error(
            "name", f"Name must be {HOLIDAY_NAME_MAX} characters or fewer."
        )
    return name


def _day_taken(
    db: Session, company_id: UUID, day: date, exclude: UUID | None = None
) -> None:
    q = db.query(FacilityHoliday).filter(
        FacilityHoliday.company_id == company_id, FacilityHoliday.day == day
    )
    if exclude is not None:
        q = q.filter(FacilityHoliday.id != exclude)
    other = q.first()
    if other is not None:
        raise field_error(
            "day", f"{day.isoformat()} is already a holiday ({other.name})."
        )


def create_holiday(
    db: Session, company_id: UUID, *, day: date, name: str
) -> dict[str, Any]:
    name = _clean_name(name)
    _day_taken(db, company_id, day)
    h = FacilityHoliday(company_id=company_id, day=day, name=name)
    db.add(h)
    safe_commit(db)
    return _holiday_out(h)


def _holiday(db: Session, company_id: UUID, holiday_id: UUID) -> FacilityHoliday:
    h = (
        db.query(FacilityHoliday)
        .filter(
            FacilityHoliday.id == holiday_id, FacilityHoliday.company_id == company_id
        )
        .first()
    )
    if h is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Holiday not found")
    return h


def update_holiday(
    db: Session,
    company_id: UUID,
    holiday_id: UUID,
    *,
    day: date | None,
    name: str | None,
) -> dict[str, Any]:
    h = _holiday(db, company_id, holiday_id)
    if day is not None:
        _day_taken(db, company_id, day, exclude=h.id)
        h.day = day
    if name is not None:
        h.name = _clean_name(name)
    safe_commit(db)
    return _holiday_out(h)


def delete_holidays(db: Session, company_id: UUID, ids: list[UUID]) -> int:
    rows = (
        db.query(FacilityHoliday)
        .filter(FacilityHoliday.company_id == company_id, FacilityHoliday.id.in_(ids))
        .all()
    )
    if len(rows) != len(set(ids)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Holiday not found")
    for h in rows:
        db.delete(h)
    safe_commit(db)
    return len(rows)


# ── Public holidays for the region ──────────────────────────────────────────

#: A company's own country comes first (Settings → Company); one with none
#: set follows the deployment's REGION (core/config.py). Public holidays come
#: from the `holidays` package, which works them out offline —
#: the region VMs need no outside calendar service.
REGION_HOLIDAY_COUNTRIES: dict[str, tuple[str, str]] = {
    "us": ("US", "United States"),
    "au": ("AU", "Australia"),
    "uae": ("AE", "United Arab Emirates"),
    "ke": ("KE", "Kenya"),
    "kenya": ("KE", "Kenya"),
}
PUBLIC_HOLIDAY_YEARS = (2000, 2100)


def _company_country(db: Session, company_id: UUID) -> tuple[str, str] | None:
    """(code, name) for the company's own country (Settings → Company), when
    the `holidays` package knows it by name or two-letter code. Many schools,
    in different countries, can share one server (Phase 15)."""
    from holidays import registry

    from api.v1.company.models import Company

    raw = db.query(Company.country).filter(Company.id == company_id).scalar()
    wanted = (raw or "").strip()
    if not wanted:
        return None
    key = "".join(ch for ch in wanted.lower() if ch.isalnum())
    for module, entry in registry.COUNTRIES.items():
        class_name, code = entry[0], entry[1]
        names = {module.replace("_", ""), class_name.lower(), code.lower()}
        if key in names:
            return code, wanted if len(wanted) > 2 else class_name
    return None


def _region_country() -> tuple[str, str]:
    country = REGION_HOLIDAY_COUNTRIES.get((config.REGION or "").lower())
    if country is None:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            detail=f"There is no public holiday calendar for region '{config.REGION}'.",
        )
    return country


def _public_holidays(code: str, year: int) -> list[tuple[date, str]]:
    """The country's public holidays in `year`, with the weekday a weekend
    holiday is observed on (US "Independence Day (observed)"), in English.
    Two on one day share the row: "Christmas Day; Boxing Day"."""
    import holidays

    cls = type(holidays.country_holidays(code))
    language = cls.default_language
    if not (language or "").startswith("en") and "en_US" in cls.supported_languages:
        language = "en_US"  # the UAE calendar defaults to Arabic
    days = holidays.country_holidays(code, years=year, language=language)
    return sorted((d, str(n)[:HOLIDAY_NAME_MAX]) for d, n in days.items())


def _check_year(db: Session, company_id: UUID, year: int | None) -> int:
    if year is None:
        return company_today(db, company_id).year
    low, high = PUBLIC_HOLIDAY_YEARS
    if not low <= year <= high:
        raise field_error("year", f"Year must be from {low} to {high}.")
    return year


def public_holidays(
    db: Session, company_id: UUID, year: int | None = None
) -> dict[str, Any]:
    """What "Add public holidays" would add for `year` (this year in the
    company's time zone by default), marking each day already listed."""
    code, country = _company_country(db, company_id) or _region_country()
    year = _check_year(db, company_id, year)
    listed = {d: n for d, n in holidays_for(db, company_id).items() if d.year == year}
    return {
        "country": country,
        "country_code": code,
        "year": year,
        "holidays": [
            {"day": d, "name": name, "listed_as": listed.get(d)}
            for d, name in _public_holidays(code, year)
        ],
    }


def add_public_holidays(
    db: Session, company_id: UUID, year: int | None = None
) -> dict[str, Any]:
    """Add the region's public holidays for `year`. A day already listed is
    left as it is — a holiday someone entered or renamed is never replaced."""
    preview = public_holidays(db, company_id, year)
    added = 0
    for h in preview["holidays"]:
        if h["listed_as"] is not None:
            continue
        db.add(FacilityHoliday(company_id=company_id, day=h["day"], name=h["name"]))
        added += 1
    safe_commit(db)
    return {
        "country": preview["country"],
        "year": preview["year"],
        "added": added,
        "skipped": len(preview["holidays"]) - added,
    }


# ── Planner settings (phase 3) ──────────────────────────────────────────────

WEIGHT_LEVELS = ("off", "low", "normal", "high")
_INT_LIMITS = {
    "room_turnaround_days": (0, 60),
    "necropsy_suite_daily_limit": (1, 1000),
    "animals_per_prosector": (1, 100),
    "routine_block_minutes": (15, 24 * 60),
    "procedure_block_minutes": (15, 24 * 60),
    "max_task_minutes_per_person": (60, 24 * 60),
}
_TIMES = ("dose_time", "am", "pm")
_WEIGHTS = ("fairness", "stability", "continuity", "preferences")
_BOOLS = ("train_counts",)


def planner_settings(db: Session, company_id: UUID) -> dict[str, Any]:
    row = (
        db.query(FacilityPlannerSettings)
        .filter(FacilityPlannerSettings.company_id == company_id)
        .first()
    )
    stored = (row.values if row else None) or {}
    return {k: stored.get(k, v) for k, v in PLANNER_DEFAULTS.items()}


def save_planner_settings(
    db: Session, company_id: UUID, user_id: UUID, patch: dict[str, Any]
) -> dict[str, Any]:
    clean: dict[str, Any] = {}
    for k, v in patch.items():
        if v is None:
            continue
        if k in _INT_LIMITS:
            lo, hi = _INT_LIMITS[k]
            if not isinstance(v, int) or not lo <= v <= hi:
                raise field_error(k, f"Must be a whole number from {lo} to {hi}.")
            clean[k] = v
        elif k in _TIMES:
            try:
                hh, mm = str(v).split(":")[:2]
                if not (0 <= int(hh) < 24 and 0 <= int(mm) < 60):
                    raise ValueError
            except ValueError as exc:
                raise field_error(k, "Give a time as HH:MM.") from exc
            clean[k] = f"{int(hh):02d}:{int(mm):02d}"
        elif k in _WEIGHTS:
            if v not in WEIGHT_LEVELS:
                raise field_error(k, "Choose off, low, normal or high.")
            clean[k] = v
        elif k in _BOOLS:
            if not isinstance(v, bool):
                raise field_error(k, "Choose yes or no.")
            clean[k] = v
    row = (
        db.query(FacilityPlannerSettings)
        .filter(FacilityPlannerSettings.company_id == company_id)
        .first()
    )
    if row is None:
        row = FacilityPlannerSettings(company_id=company_id, values={})
        db.add(row)
    row.values = {**(row.values or {}), **clean}
    row.updated_by_id = user_id
    safe_commit(db)
    return planner_settings(db, company_id)


# ── Room rules ──────────────────────────────────────────────────────────────
# Per room (Alf, 2026-12-01): a room with no rules may be used for any work;
# once it has rules, only for those Task Types.


def room_rules(db: Session, company_id: UUID) -> dict[UUID, set[UUID]]:
    """{room id: the Task Types it allows}; rooms not listed allow anything."""
    out: dict[UUID, set[UUID]] = {}
    for room_id, tt in db.query(
        FacilityRoomTaskType.room_id, FacilityRoomTaskType.task_type_id
    ).filter(FacilityRoomTaskType.company_id == company_id):
        out.setdefault(room_id, set()).add(tt)
    return out


def list_room_rules(db: Session, company_id: UUID) -> list[dict[str, Any]]:
    names = _task_type_names(db, company_id)
    rooms = {
        r.id: (r.name, t)
        for r, t in db.query(Room, RoomType.name)
        .outerjoin(RoomType, RoomType.id == Room.room_type_id)
        .filter(Room.company_id == company_id)
        .all()
    }
    rows = (
        db.query(FacilityRoomTaskType)
        .filter(FacilityRoomTaskType.company_id == company_id)
        .all()
    )
    out = [
        {
            "id": r.id,
            "room_id": r.room_id,
            "room_name": rooms.get(r.room_id, ("", None))[0],
            "room_type_name": rooms.get(r.room_id, ("", None))[1],
            "task_type_id": r.task_type_id,
            "task_type_name": names.get(r.task_type_id, "(inactive Task Type)"),
        }
        for r in rows
    ]
    return sorted(
        out, key=lambda x: (x["room_name"].lower(), x["task_type_name"].lower())
    )


def create_room_rules(
    db: Session, company_id: UUID, *, room_id: UUID, task_type_ids: list[UUID]
) -> list[dict[str, Any]]:
    """Allow Task Types in a room. Ones it already allows are left as they are."""
    room = (
        db.query(Room).filter(Room.id == room_id, Room.company_id == company_id).first()
    )
    if room is None:
        raise field_error("room_id", "Choose a room.")
    wanted = list(dict.fromkeys(task_type_ids))
    if not wanted:
        raise field_error("task_type_ids", "Choose at least one Task Type.")
    active = {
        t
        for (t,) in db.query(FacilityTaskType.id).filter(
            FacilityTaskType.company_id == company_id,
            FacilityTaskType.id.in_(wanted),
            FacilityTaskType.is_active.is_(True),
        )
    }
    if len(active) != len(wanted):
        raise field_error("task_type_ids", "Choose active Task Types only.")
    have = room_rules(db, company_id).get(room_id, set())
    added = []
    for tt in wanted:
        if tt in have:
            continue
        row = FacilityRoomTaskType(
            company_id=company_id, room_id=room_id, task_type_id=tt
        )
        db.add(row)
        added.append(row)
    safe_commit(db)
    ids = {r.id for r in added}
    return [r for r in list_room_rules(db, company_id) if r["id"] in ids]


def set_room_rules(
    db: Session, company_id: UUID, *, room_id: UUID, task_type_ids: list[UUID]
) -> list[dict[str, Any]]:
    """Make a room's rules exactly ``task_type_ids``. An empty list removes
    them all: the room may then be used for any work. A Task Type made
    inactive since may stay; a new one must be active."""
    room = (
        db.query(Room).filter(Room.id == room_id, Room.company_id == company_id).first()
    )
    if room is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Room not found")
    wanted = set(task_type_ids)
    rows = {
        r.task_type_id: r
        for r in db.query(FacilityRoomTaskType).filter(
            FacilityRoomTaskType.company_id == company_id,
            FacilityRoomTaskType.room_id == room_id,
        )
    }
    new = wanted - set(rows)
    if new:
        active = {
            t
            for (t,) in db.query(FacilityTaskType.id).filter(
                FacilityTaskType.company_id == company_id,
                FacilityTaskType.id.in_(new),
                FacilityTaskType.is_active.is_(True),
            )
        }
        if active != new:
            raise field_error("task_type_ids", "Choose active Task Types only.")
    for tt, row in rows.items():
        if tt not in wanted:
            db.delete(row)
    for tt in new:
        db.add(
            FacilityRoomTaskType(
                company_id=company_id, room_id=room_id, task_type_id=tt
            )
        )
    safe_commit(db)
    return [r for r in list_room_rules(db, company_id) if r["room_id"] == room_id]


def delete_room_rules(db: Session, company_id: UUID, ids: list[UUID]) -> int:
    rows = (
        db.query(FacilityRoomTaskType)
        .filter(
            FacilityRoomTaskType.company_id == company_id,
            FacilityRoomTaskType.id.in_(ids),
        )
        .all()
    )
    if len(rows) != len(set(ids)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Room rule not found")
    for r in rows:
        db.delete(r)
    safe_commit(db)
    return len(rows)
