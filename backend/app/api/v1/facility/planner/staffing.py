"""Study planner, phase 3: rooms and people for a reservation's plan.

The engine's tasks become pieces of work (``events.tasks_to_events``); Alf
Botchway's rules (``rules.plan_resources``) then choose a room for each and
qualified, free people for each slot, gaps are filled by moving people
(``swaps.repair``) and workloads are evened out (``optimize.improve``). This
module only loads the rules' inputs from Facility, HR and Calendar:

* rooms: active Facility rooms, the Task Types their room type allows (room
  rules), their capacity for the species, maintenance status, other Facility
  tasks in them and other reservations' housing (with the turnaround);
* housing: the rooms booked on the reservation itself (its lines) - Facility's
  booking is the authority; with none, the rules propose rooms to book;
* people: active HR employees with a Kamilora login; approved Hands-On Training
  (competent to perform, or approved to train) for the kind of work's Training
  Skill and the species ("any species" skills and HR species count); approved
  leave (requested leave is a warning); daily and weekly hours; busy calendar
  entries and other Facility work; consultants (HR Contractor) last;
* the reservation's own applied tasks are left out of "busy" (they are what is
  being planned) - their people are the plan's starting point, never moved by
  the optimiser while in someone's calendar, and declines are respected.
"""

from __future__ import annotations

import hashlib
import logging
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import or_, text
from sqlalchemy.orm import Session

from core.validators import company_zone

from ..models import (
    FacilityChildTask,
    FacilityChildTaskPersonnelLink,
    FacilityReservation,
    FacilityReservationLine,
    FacilityTask,
    FacilityTaskType,
    ReservationState,
    Room,
    RoomConnection,
    RoomSpeciesCapacity,
    RoomStatus,
    RoomType,
)
from . import optimize, swaps
from . import rules as R
from .config import (
    DOSING,
    dose_route_kind,
    holidays_for,
    planner_settings,
    room_rules,
    work_kind_map,
)
from .events import (
    HOUSING_ROLE,
    RESTRAINT_ROLE,
    housing_groups,
    key_dates,
    tasks_to_events,
)
from .models import FacilityPlanPins
from .people import preference_note, prefs_for, terms_for

logger = logging.getLogger(__name__)

#: Stands in for the "Animal housing" Task Type on the reservation's own booked
#: rooms, so they count as housing without a room rule for them.
BOOKED_HOUSING = "reservation-housing"
LEVELS = {"off": 0.0, "low": 0.5, "normal": 1.0, "high": 2.0}
ANY_SPECIES_NAMES = {
    "any",
    "any species",
    "all",
    "all species",
    "n/a",
    "na",
    "not applicable",
    "none",
    "no species",
    "non-species specific",
    "not species specific",
    "general",
    "generic",
}
_SPECIES_ALIASES = {
    "mouse": ("mice",),
    "mice": ("mouse",),
    "dog": ("beagle", "canine"),
    "monkey": ("cynomolgus", "macaque", "nhp", "primate", "rhesus"),
    "nhp": ("cynomolgus", "macaque", "monkey", "primate", "rhesus"),
    "pig": ("minipig", "mini-pig", "swine", "porcine"),
    "minipig": ("mini-pig", "gottingen", "göttingen"),
    "rabbit": ("lapine",),
    "rat": ("sprague", "wistar"),
}


# ── Helpers ─────────────────────────────────────────────────────────────────


def _local_parts(
    start: datetime, end: datetime, tz: ZoneInfo
) -> list[tuple[date, int, int]]:
    """A UTC interval as (local date, start minute, end minute), split at midnight."""
    if start.tzinfo is None:
        start = start.replace(tzinfo=UTC)
    if end.tzinfo is None:
        end = end.replace(tzinfo=UTC)
    a, b = start.astimezone(tz), end.astimezone(tz)
    out = []
    d = a.date()
    while d <= b.date():
        s = a.hour * 60 + a.minute if d == a.date() else 0
        e = b.hour * 60 + b.minute if d == b.date() else 1440
        if e > s:
            out.append((d, s, e))
        d += timedelta(days=1)
    return out


def _utc_window(first: date, last: date, tz: ZoneInfo) -> tuple[datetime, datetime]:
    return (
        datetime.combine(first, time.min, tz).astimezone(UTC),
        datetime.combine(last + timedelta(days=1), time.min, tz).astimezone(UTC),
    )


def jsonable(x: Any) -> Any:
    if isinstance(x, dict):
        return {str(k): jsonable(v) for k, v in x.items()}
    if isinstance(x, list | tuple):
        return [jsonable(v) for v in x]
    if isinstance(x, set):
        return sorted(jsonable(v) for v in x)
    if isinstance(x, date | datetime):
        return x.isoformat()
    if isinstance(x, UUID):
        return str(x)
    return x


def _species(
    db: Session, reservation: FacilityReservation, design: str | None
) -> tuple[str | None, str | None]:
    """The HR species: the reservation's own, else matched from the design's words
    ("Sprague Dawley rats" -> Rat)."""
    from api.v1.hr.models import Species

    if reservation.species_id:
        sp = db.query(Species).filter(Species.id == reservation.species_id).first()
        if sp is not None:
            return str(sp.id), sp.name
    if not design:
        return None, None
    words = design.lower()
    best = None
    for sid, name in db.query(Species.id, Species.name).filter(
        Species.company_id == reservation.company_id
    ):
        n = (name or "").lower().strip()
        stem = n[:-1] if n.endswith("s") else n
        matches = (
            n in words
            or (stem and stem in words)
            or any(a in words for a in _SPECIES_ALIASES.get(stem, ()))
        )
        if matches and (best is None or len(name) > len(best[1])):
            best = (str(sid), name)
    return best or (None, None)


# ── Roles ───────────────────────────────────────────────────────────────────


def load_roles(
    db: Session, company_id: UUID, housing_booked: bool
) -> tuple[dict[str, R.Role], set[str]]:
    """Kinds of work as the rules' roles, and the HR skill ids marked "any species"."""
    kinds = work_kind_map(db, company_id)
    tt_ids = {k["task_type_id"] for k in kinds.values() if k["task_type_id"]}
    skill_of = (
        {
            tid: sid
            for tid, sid in db.query(FacilityTaskType.id, FacilityTaskType.skill_id)
            .filter(FacilityTaskType.id.in_(tt_ids))
            .all()
        }
        if tt_ids
        else {}
    )
    roles: dict[str, R.Role] = {}
    any_species: set[str] = set()
    for k in kinds.values():
        label, tt = k["skill"], k["task_type_id"]
        sk = str(skill_of[tt]) if tt and skill_of.get(tt) else None
        if k["any_species"] and sk:
            any_species.add(sk)
        if k["no_training"]:
            roles[label] = R.Role(
                label,
                str(tt) if tt else None,
                R.NO_TRAINING + label,
                no_training=True,
                hr_skill_id=sk,
            )
        else:
            roles[label] = R.Role(label, str(tt) if tt else None, sk, hr_skill_id=sk)
    housing = roles.get(HOUSING_ROLE)
    if housing_booked and (housing is None or housing.task_type_id is None):
        roles[HOUSING_ROLE] = R.Role(HOUSING_ROLE, BOOKED_HOUSING, None)
    if RESTRAINT_ROLE not in roles:
        roles[RESTRAINT_ROLE] = R.Role(
            RESTRAINT_ROLE, None, R.NO_TRAINING + RESTRAINT_ROLE, no_training=True
        )
    return roles, any_species


# ── Rooms ───────────────────────────────────────────────────────────────────


def load_rooms(
    db: Session,
    reservation: FacilityReservation,
    species_id: str | None,
    housing_rooms: set[str],
    housing_tt: str | None,
    own_tasks: set[UUID],
    first: date,
    last: date,
    tz: ZoneInfo,
) -> list[R.RoomInfo]:
    cid = reservation.company_id
    t0, t1 = _utc_window(first, last, tz)
    rules = room_rules(db, cid)
    species_cap: dict[Any, int] = {}
    if species_id:
        species_cap = dict(
            db.query(RoomSpeciesCapacity.room_id, RoomSpeciesCapacity.capacity)
            .filter(
                RoomSpeciesCapacity.company_id == cid,
                RoomSpeciesCapacity.species_id == UUID(species_id),
            )
            .all()
        )
    links: dict[str, set[str]] = {}
    for a, b in db.query(RoomConnection.room_a_id, RoomConnection.room_b_id).filter(
        RoomConnection.company_id == cid
    ):
        links.setdefault(str(a), set()).add(str(b))
        links.setdefault(str(b), set()).add(str(a))
    info: dict[str, R.RoomInfo] = {}
    for room, type_name in (
        db.query(Room, RoomType.name)
        .outerjoin(RoomType, RoomType.id == Room.room_type_id)
        .filter(Room.company_id == cid, Room.is_active.is_(True))
        .order_by(Room.name)
    ):
        rid = str(room.id)
        maint = room.status == RoomStatus.maintenance
        types = {str(t) for t in rules.get(room.id, set())}
        if rid in housing_rooms and housing_tt:
            types.add(housing_tt)  # booked on this reservation: its housing
        info[rid] = R.RoomInfo(
            id=rid,
            name=room.name,
            type_name=type_name,
            task_types=types,
            capacity=species_cap.get(room.id, room.capacity or 0),
            available=not maint,
            status_note="Under maintenance" if maint else None,
            connections=links.get(rid, set()),
            any_task=room.id not in rules,
        )
    # Other Facility work booked in rooms (this plan's own tasks are being replanned).
    q = db.query(
        FacilityTask.id,
        FacilityTask.room_id,
        FacilityTask.scheduled_start,
        FacilityTask.scheduled_end,
    ).filter(
        FacilityTask.company_id == cid,
        FacilityTask.scheduled_start < t1,
        FacilityTask.scheduled_end > t0,
    )
    for tid, room_id, s, e in q:
        if tid in own_tasks:
            continue
        r = info.get(str(room_id))
        if r:
            r.busy += [
                R.Busy(d, a, b, "Facility task", "facility")
                for d, a, b in _local_parts(s, e, tz)
            ]
    # Rooms blocked by general facility work (phase 6).
    from .work import blocked_rooms

    for room_id, d, a, b, what in blocked_rooms(db, cid, first, last):
        r = info.get(room_id)
        if r:
            r.busy.append(R.Busy(d, a, b, what, "facility_work"))
    # Housing booked by other reservations.
    for room_id, a, b, no, num in (
        db.query(
            FacilityReservationLine.room_id,
            FacilityReservationLine.check_in,
            FacilityReservationLine.check_out,
            FacilityReservation.reservation_no,
            FacilityReservation.study_number,
        )
        .join(
            FacilityReservation,
            FacilityReservation.id == FacilityReservationLine.reservation_id,
        )
        .filter(
            FacilityReservationLine.company_id == cid,
            FacilityReservation.id != reservation.id,
            FacilityReservation.is_active.is_(True),
            FacilityReservation.state.notin_(
                [ReservationState.cancel, ReservationState.draft]
            ),
            FacilityReservationLine.check_in <= last,
            FacilityReservationLine.check_out >= first,
        )
    ):
        r = info.get(str(room_id))
        if r:
            r.occupied.append((a, b, num or no))
    return list(info.values())


# ── People ──────────────────────────────────────────────────────────────────


def technical_pool(db: Session, company_id: UUID) -> set[str]:
    """Who may do "no training needed" work and restraint: the Facility Technician group."""
    from api.v1.security_groups.models import SecurityGroup, UserGroup

    return {
        str(u)
        for (u,) in db.query(UserGroup.user_id)
        .join(SecurityGroup, SecurityGroup.id == UserGroup.group_id)
        .filter(
            SecurityGroup.app_name == "facility",
            SecurityGroup.name == "Facility Technician",
            UserGroup.company_id == company_id,
        )
    }


def _calendar_busy(
    db: Session, company_id: UUID, users: list[str], own_events: list[UUID], t0, t1
):
    if not users:
        return []
    sql = text(
        """
        SELECT a.user_id, e.start_at, e.end_at, e.title
        FROM calendar_events e JOIN calendar_attendees a ON a.event_id = e.id
        WHERE e.company_id = :company AND NOT e.is_cancelled AND e.show_as::text = 'busy'
          AND a.status::text <> 'declined' AND a.user_id = ANY(CAST(:users AS uuid[]))
          AND e.start_at < :t1 AND e.end_at > :t0
          AND NOT (e.id = ANY(CAST(:own AS uuid[])))
          AND coalesce(e.res_model, '') <> 'facility_work.task'
        UNION ALL
        SELECT e.owner_id, e.start_at, e.end_at, e.title
        FROM calendar_events e
        WHERE e.company_id = :company AND NOT e.is_cancelled AND e.show_as::text = 'busy'
          AND e.owner_id = ANY(CAST(:users AS uuid[]))
          AND e.start_at < :t1 AND e.end_at > :t0
          AND NOT EXISTS (SELECT 1 FROM calendar_attendees x WHERE x.event_id = e.id)
          AND coalesce(e.res_model, '') NOT IN ('facility_schedule_detail', 'facility_child_task', 'facility_task')
          AND NOT (e.id = ANY(CAST(:own AS uuid[])))
        """
    )
    return db.execute(
        sql,
        {
            "company": company_id,
            "users": users,
            "own": [str(x) for x in own_events],
            "t0": t0,
            "t1": t1,
        },
    ).all()


def load_people(
    db: Session,
    company_id: UUID,
    species_id: str | None,
    roles: dict[str, R.Role],
    any_species_skills: set[str],
    own_events: list[UUID],
    first: date,
    last: date,
    tz: ZoneInfo,
    terms: dict[str, Any] | None = None,
    train_counts: bool = True,
) -> list[R.PersonInfo]:
    """Everyone the rules may book. ``terms`` are consultants' agreed terms
    (people.terms_for); ``train_counts`` is the planner setting that lets HR's
    "approved to train" qualify a person (off: competent to perform only)."""
    from api.v1.hr.models import (
        ApprovalState,
        Employee,
        EmployeeLeave,
        EmployeeStatus,
        HandsOnRecord,
        LeaveStatus,
        Species,
        TrainingSkill,
    )

    # Whole weeks (Monday to Sunday), so weekly hours count everything in those weeks.
    first = first - timedelta(days=first.weekday())
    last = last + timedelta(days=6 - last.weekday())
    t0, t1 = _utc_window(first, last, tz)
    employees = (
        db.query(Employee)
        .filter(
            Employee.company_id == company_id,
            Employee.status == EmployeeStatus.active,
            Employee.user_id.isnot(None),
        )
        .all()
    )
    by_emp = {e.id: e for e in employees}
    untrained = {r.skill_id for r in roles.values() if r.no_training and r.skill_id}
    skill_ids = {r.skill_id for r in roles.values() if r.skill_id} - untrained
    skill_uuids = [UUID(x) for x in skill_ids]
    skill_names = (
        {
            str(k): v
            for k, v in db.query(TrainingSkill.id, TrainingSkill.name).filter(
                TrainingSkill.id.in_(skill_uuids)
            )
        }
        if skill_ids
        else {}
    )
    free_species = {
        i
        for i, n in db.query(Species.id, Species.name).filter(
            Species.company_id == company_id
        )
        if " ".join((n or "").lower().replace("-", " ").split()) in ANY_SPECIES_NAMES
    }
    approved: set[tuple[Any, str]] = set()
    performs: set[tuple[Any, str]] = set()
    if skill_ids and employees:
        for emp, sk, sp, perform in db.query(
            HandsOnRecord.employee_id,
            HandsOnRecord.skill_id,
            HandsOnRecord.species_id,
            HandsOnRecord.state_perform,
        ).filter(
            HandsOnRecord.employee_id.in_(by_emp),
            HandsOnRecord.skill_id.in_(skill_uuids),
            or_(
                HandsOnRecord.state_perform == ApprovalState.approved,
                HandsOnRecord.state_train == ApprovalState.approved,
            )
            if train_counts
            else HandsOnRecord.state_perform == ApprovalState.approved,
        ):
            if (
                str(sk) in any_species_skills
                or sp in free_species
                or (species_id and str(sp) == species_id)
            ):
                approved.add((emp, str(sk)))
                if perform == ApprovalState.approved:
                    performs.add((emp, str(sk)))
    leave: dict[Any, list[tuple[date, date]]] = {}
    pending: dict[Any, list[tuple[date, date]]] = {}
    if employees:
        for emp, a, b, st in db.query(
            EmployeeLeave.employee_id,
            EmployeeLeave.start_date,
            EmployeeLeave.end_date,
            EmployeeLeave.status,
        ).filter(
            EmployeeLeave.employee_id.in_(by_emp),
            EmployeeLeave.status.in_([LeaveStatus.approved, LeaveStatus.pending]),
            EmployeeLeave.start_date <= last,
            EmployeeLeave.end_date >= first,
        ):
            (leave if st == LeaveStatus.approved else pending).setdefault(
                emp, []
            ).append((a, b))
    user_of = {str(e.user_id): e for e in employees}
    pool = technical_pool(db, company_id) if untrained else set()
    busy: dict[str, list[R.Busy]] = {}
    for u, s, e, title in _calendar_busy(
        db, company_id, list(user_of), own_events, t0, t1
    ):
        busy.setdefault(str(u), []).extend(
            R.Busy(d, a, b, title or "Calendar entry", "calendar", False)
            for d, a, b in _local_parts(s, e, tz)
        )
    for u, s, e in (
        db.query(
            FacilityChildTaskPersonnelLink.user_id,
            FacilityChildTask.scheduled_start,
            FacilityChildTask.scheduled_end,
        )
        .join(
            FacilityChildTask,
            FacilityChildTask.id == FacilityChildTaskPersonnelLink.child_task_id,
        )
        .filter(
            FacilityChildTaskPersonnelLink.company_id == company_id,
            FacilityChildTask.is_completed.is_(False),
            FacilityChildTask.scheduled_start < t1,
            FacilityChildTask.scheduled_end > t0,
        )
    ):
        busy.setdefault(str(u), []).extend(
            R.Busy(d, a, b, "Facility task", "facility")
            for d, a, b in _local_parts(s, e, tz)
        )
    # General facility work (phase 6): read from its assignments, published or
    # not (its calendar entries are left out above so nothing counts twice).
    from .work import busy_people

    for u, d, a, b, what in busy_people(db, company_id, list(user_of), first, last):
        busy.setdefault(u, []).append(R.Busy(d, a, b, what, "facility_work"))
    people = []
    for uid, emp in sorted(
        user_of.items(), key=lambda x: (x[1].last_name or "", x[1].first_name or "")
    ):
        q: dict[str, date] = {}
        why: dict[str, str] = {}
        for sk in skill_ids:
            if (emp.id, sk) in approved:
                q[sk] = R.NO_EXPIRY
            else:
                name = skill_names.get(sk) or "this Training Skill"
                why[sk] = f"No approved Hands-On Training in {name}" + (
                    ""
                    if sk in any_species_skills
                    else " for this species"
                    if species_id
                    else " (species unknown)"
                )
        for sk in untrained:
            if uid in pool:
                q[sk] = R.NO_EXPIRY
            else:
                why[sk] = "Not in the technical pool (Facility Technician group)"
        et = getattr(emp.employment_type, "value", emp.employment_type)
        consultant = et == "contractor"
        t = (terms or {}).get(uid) if consultant else None
        people.append(
            R.PersonInfo(
                user_id=uid,
                name=f"{(emp.preferred_name or emp.first_name or '').strip()} {emp.last_name or ''}".strip(),
                max_daily_minutes=int(float(emp.max_daily_hours or 8) * 60),
                qualified_until=q,
                not_qualified=why,
                leave=leave.get(emp.id, []),
                busy=busy.get(uid, []),
                consultant=consultant,
                last_resort=consultant and (t is None or bool(t.last_resort)),
                available_from=t.available_from if t else None,
                available_to=t.available_to if t else None,
                weekdays=tuple(sorted(int(x) for x in (t.weekdays or []))) if t else (),
                train_only={
                    sk
                    for sk in q
                    if sk not in untrained and (emp.id, sk) not in performs
                },
                max_weekly_minutes=int(float(emp.max_weekly_hours or 0) * 60),
                pending_leave=pending.get(emp.id, []),
            )
        )
    return people


# ── The reservation's own applied plan ──────────────────────────────────────


def own_plan_state(db: Session, reservation_id: UUID):
    """The reservation's applied tasks: {event key: task}, their calendar event
    ids, who declined each and who is on each in their calendar (never moved)."""
    from api.v1.calendar.models import AttendeeStatus, CalendarAttendee

    tasks = {
        t.plan_key: t
        for t in db.query(FacilityTask).filter(
            FacilityTask.reservation_id == reservation_id,
            FacilityTask.plan_key.isnot(None),
        )
    }
    by_event = {t.calendar_event_id: k for k, t in tasks.items() if t.calendar_event_id}
    declined: dict[str, set[str]] = {}
    locked: dict[str, set[str]] = {}
    if by_event:
        for ev, uid, st in db.query(
            CalendarAttendee.event_id, CalendarAttendee.user_id, CalendarAttendee.status
        ).filter(
            CalendarAttendee.event_id.in_(list(by_event)),
            CalendarAttendee.is_organizer.is_(False),
        ):
            target = declined if st == AttendeeStatus.declined else locked
            target.setdefault(by_event[ev], set()).add(str(uid))
    return tasks, list(by_event), declined, locked


def load_pins(db: Session, reservation_id: UUID) -> dict[str, Any]:
    row = (
        db.query(FacilityPlanPins)
        .filter(FacilityPlanPins.reservation_id == reservation_id)
        .first()
    )
    return dict(row.pins or {}) if row else {}


def clean_pins(raw: dict[str, Any] | None) -> dict[str, Any]:
    raw = raw or {}
    staff = {str(k)[:300]: str(v) for k, v in (raw.get("staff") or {}).items() if v}
    rooms = {str(k)[:300]: str(v) for k, v in (raw.get("rooms") or {}).items() if v}
    return {
        "staff": dict(list(staff.items())[:5000]),
        "rooms": dict(list(rooms.items())[:5000]),
    }


# ── Planning ────────────────────────────────────────────────────────────────


def dose_by_route(
    tasks: list[dict[str, Any]], model: dict[str, Any], kinds: dict[str, dict[str, Any]]
) -> None:
    """Book each dose task as "Dosing (<route>)" for its groups' route when
    that kind of work has a Task Type (e.g. Dose - SC), else as "Dosing".
    Changes the tasks in place, so the plan, its schedules and its staffing
    all use the same kind."""
    method_of = {
        str(g.get("number")): (g.get("method") or "") for g in model.get("groups") or []
    }
    for t in tasks:
        if (
            t.get("kind") != "dose"
            or (t.get("skill") or "").strip().lower() != DOSING.lower()
        ):
            continue
        methods = {method_of.get(str(g)) for g in t.get("groups") or []} - {None, ""}
        if len(methods) != 1:
            continue  # groups dosed by different routes in one task: keep "Dosing"
        label = dose_route_kind(methods.pop())
        if label and (kinds.get(label.lower()) or {}).get("task_type_id"):
            t["skill"] = label


class Context:
    """Everything the rules need for one reservation's plan."""

    def __init__(
        self,
        db: Session,
        reservation: FacilityReservation,
        model: dict[str, Any],
        tasks: list[dict[str, Any]],
        waves: list[dict[str, Any]] | None,
        library,
        sticky: dict[str, str] | None,
    ):
        cid = reservation.company_id
        self.reservation = reservation
        self.settings = planner_settings(db, cid)
        self.tz = company_zone(db, cid)
        self.holidays = holidays_for(db, cid)
        sp = model.get("species") or {}
        self.design_species = sp.get("label") or sp.get("name")
        species_key = sp.get("name")
        restrain = {
            e.key
            for e in library.entries
            if species_key and species_key in (e.restrain or [])
        }
        dose_by_route(tasks, model, work_kind_map(db, cid))
        self.events = tasks_to_events(tasks, self.settings, restrain)
        self.timeline = {
            "events": self.events,
            "key_dates": key_dates(tasks),
            "warnings": [],
        }
        self.groups, self.spares = housing_groups(model, waves)
        self.species_id, self.species_name = _species(
            db, reservation, self.design_species
        )
        booked = [
            str(r)
            for (r,) in db.query(FacilityReservationLine.room_id)
            .filter(FacilityReservationLine.reservation_id == reservation.id)
            .distinct()
        ]
        self.booked_housing = booked
        self.roles, self.any_species = load_roles(db, cid, housing_booked=bool(booked))
        self.own_tasks, own_events, self.declined, self.locked = own_plan_state(
            db, reservation.id
        )
        self.sticky = sticky or {}
        self.prefs = prefs_for(db, cid)
        self.rooms: list[R.RoomInfo] = []
        self.people: list[R.PersonInfo] = []
        self.weights = {
            k: optimize.DEFAULT_WEIGHTS[k]
            * LEVELS.get(self.settings.get(k, "normal"), 1.0)
            for k in optimize.DEFAULT_WEIGHTS
        }
        if self.events:
            first, last = self.window()
            housing_tt = (
                self.roles.get(HOUSING_ROLE) or R.Role(HOUSING_ROLE, None, None)
            ).task_type_id
            self.rooms = load_rooms(
                db,
                reservation,
                self.species_id,
                set(booked),
                housing_tt,
                {t.id for t in self.own_tasks.values()},
                first,
                last,
                self.tz,
            )
            self.people = load_people(
                db,
                cid,
                self.species_id,
                self.roles,
                self.any_species,
                own_events,
                first,
                last,
                self.tz,
                terms=terms_for(db, cid),
                train_counts=bool(self.settings.get("train_counts", True)),
            )

    def window(self) -> tuple[date, date]:
        kd = self.timeline["key_dates"]
        dates = [date.fromisoformat(e["date"]) for e in self.events]
        first = min([date.fromisoformat(kd["animals_arrive"])] + dates) - timedelta(
            days=1
        )
        last = max(dates) + timedelta(
            days=int(self.settings.get("room_turnaround_days", 3)) + 1
        )
        return first, last

    def plan(self, pins: dict[str, Any]) -> dict[str, Any]:
        rules_pins = {
            "rooms": pins.get("rooms") or {},
            "staff": pins.get("staff") or {},
        }
        if self.booked_housing:
            # Housing is what the reservation booked (Facility's own decision).
            rules_pins["housing"] = self.booked_housing
            rules_pins["split_approved"] = True
        settings = {
            "room_turnaround_days": self.settings["room_turnaround_days"],
            "necropsy_suite_daily_limit": self.settings["necropsy_suite_daily_limit"],
        }
        result = R.plan_resources(
            self.timeline,
            self.groups,
            self.spares,
            self.rooms,
            self.people,
            self.roles,
            settings,
            rules_pins,
            self.sticky,
            self.declined,
        )
        swaps.repair(result, self.people, self.roles, self.declined, self.locked)
        seed = int(hashlib.sha1(str(self.reservation.id).encode()).hexdigest()[:8], 16)
        optimize.improve(
            result,
            self.people,
            self.roles,
            self.declined,
            self.locked,
            self.sticky,
            seed,
            weights=self.weights,
            prefs=self.prefs,
        )
        self._tag(result)
        if self.species_id is None:
            result["warnings"].insert(
                0,
                {
                    "key": "species",
                    "severity": "blocker",
                    "overridable": False,
                    "date": None,
                    "groups": [],
                    "message": (
                        f"The study species ({self.design_species}) isn't in HR's species list, so room capacities and "
                        "training can't be checked. Give the reservation its species, or add it in HR → Training Setup → "
                        "Species."
                        if self.design_species
                        else "Neither the reservation nor the study model has a species, so training can't be checked."
                    ),
                },
            )
        if not self.booked_housing and result["housing"].get("rooms"):
            names = " + ".join(r["name"] for r in result["housing"]["rooms"])
            from_plan = bool(self.reservation.dates_from_plan)
            result["warnings"].insert(
                0,
                {
                    "key": "housing-book",
                    # New Planning books the suggested rooms when the plan is applied.
                    "severity": "info" if from_plan else "blocker",
                    "overridable": False,
                    "date": None,
                    "groups": [],
                    "message": (
                        f"Housing: {names}. Booked on the reservation when you apply."
                        if from_plan
                        else f"No housing room is booked on the reservation. Suggested: {names}. Add it under "
                        "Rooms on the reservation, then preview again."
                    ),
                },
            )
        sev = [w["severity"] for w in result["warnings"]]
        result["counts"] = {k: sev.count(k) for k in ("blocker", "check", "info")}
        return jsonable(result)

    def _tag(self, result: dict[str, Any]) -> None:
        """Mark consultants' slots and those held only through approval to train,
        and warn about requested (not yet approved) leave."""
        cons = {p.user_id for p in self.people if p.consultant}
        by_user = {p.user_id: p for p in self.people}
        pending: dict[str, tuple[str, tuple[date, date], list[dict]]] = {}
        for e in result.get("events", []):
            for s in e.get("slots", []):
                s["consultant"] = bool(s.get("user_id")) and s["user_id"] in cons
                r = self.roles.get(s.get("role"))
                p = by_user.get(s.get("user_id"))
                s["train_only"] = bool(
                    p and r and r.skill_id and r.skill_id in p.train_only
                )
                asked = (
                    p.leave_requested(R._d(e["date"]))
                    if p and s.get("status") in ("ok", "over_hours")
                    else None
                )
                s["leave_requested"] = bool(asked)
                if asked:
                    pending.setdefault(p.user_id, (p.name, asked, []))[2].append(e)
        for uid, (name, (a, b), es) in sorted(pending.items(), key=lambda x: x[1][0]):
            days = sorted({R._d(x["date"]) for x in es})
            result["warnings"].append(
                {
                    "key": f"leave-requested|{uid}",
                    "severity": "check",
                    "overridable": False,
                    "date": days[0],
                    "groups": [],
                    "message": f"{name} has asked for leave {a:%d %b} - {b:%d %b} (not approved yet) and is planned on "
                    f"{len(es)} task(s) then.",
                }
            )
        for w in result.get("workload", []) or []:
            w["consultant"] = w.get("user_id") in cons

    def candidates(
        self, result_pins: dict[str, Any], event_key: str, role: str
    ) -> list[dict[str, Any]]:
        rules_pins = {
            "rooms": result_pins.get("rooms") or {},
            "staff": result_pins.get("staff") or {},
        }
        if self.booked_housing:
            rules_pins["housing"], rules_pins["split_approved"] = (
                self.booked_housing,
                True,
            )
        result = R.plan_resources(
            self.timeline,
            self.groups,
            self.spares,
            self.rooms,
            self.people,
            self.roles,
            {
                "room_turnaround_days": self.settings["room_turnaround_days"],
                "necropsy_suite_daily_limit": self.settings[
                    "necropsy_suite_daily_limit"
                ],
            },
            rules_pins,
            self.sticky,
            self.declined,
        )
        out = R.candidates_for(
            result,
            self.timeline,
            event_key,
            role,
            self.people,
            self.roles,
            self.declined,
        )
        ev = next((e for e in self.events if e["key"] == event_key), None)
        for c in out:
            c["preference"] = (
                preference_note(
                    self.prefs, c["user_id"], date.fromisoformat(ev["date"])
                )
                if ev and self.weights.get("preferences")
                else None
            )
        return jsonable(out)
