"""Who can be planned when (phase 3 follow-up, from Alf Botchway's planner
settings): consultants' agreed terms and staff day preferences.

* A consultant is an active employee with HR employment type Contractor and an
  Kamilora login. Their terms say from and until when, and on which weekdays, they
  can be booked, and whether they are used only when no trained employee is
  free (``last_resort``, the default). No terms row = any day, last resort.
* A preference is a weekday or one date someone prefers to work or asked to
  avoid. It is never a rule: the optimiser weighs it at the "Preferences" level
  in Planner Settings, and a candidate list says so.
"""

from __future__ import annotations

from datetime import date
from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from core.config import config
from core.db import safe_commit
from core.validators import clean_text, field_error

from .models import FacilityConsultantTerms, FacilityStaffPreference
from .optimize import Prefs

KINDS = {"prefer": "Prefers", "avoid": "Would rather not"}
WEEKDAYS = [
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
]


def _staff(db: Session, company_id: UUID) -> dict[str, dict[str, Any]]:
    from api.v1.hr.models import Employee, EmployeeStatus, EmploymentType

    rows = (
        db.query(Employee)
        .filter(
            Employee.company_id == company_id,
            Employee.status == EmployeeStatus.active,
            Employee.user_id.isnot(None),
        )
        .all()
    )
    return {
        str(e.user_id): {
            "user_id": str(e.user_id),
            "name": f"{(e.preferred_name or e.first_name or '').strip()} {e.last_name or ''}".strip(),
            "consultant": e.employment_type == EmploymentType.contractor,
        }
        for e in rows
    }


# ── Read by the planner ─────────────────────────────────────────────────────


def terms_for(db: Session, company_id: UUID) -> dict[str, FacilityConsultantTerms]:
    return {
        str(t.user_id): t
        for t in db.query(FacilityConsultantTerms).filter(
            FacilityConsultantTerms.company_id == company_id
        )
    }


def prefs_for(db: Session, company_id: UUID) -> Prefs:
    rows: dict[str, list[tuple[str, int | None, date | None]]] = {}
    for p in db.query(FacilityStaffPreference).filter(
        FacilityStaffPreference.company_id == company_id
    ):
        rows.setdefault(str(p.user_id), []).append((p.kind, p.weekday, p.day))
    return Prefs(rows)


def preference_note(prefs: Prefs, uid: str, d: date) -> str | None:
    v = prefs.of(uid, d)
    if v == 0:
        return None
    on_date = any(day == d for _, _, day in prefs.rows.get(uid, ()))
    if v > 0:
        return "Prefers this day" if on_date else f"Prefers {WEEKDAYS[d.weekday()]}s"
    return (
        "Asked to avoid this day"
        if on_date
        else f"Would rather not work {WEEKDAYS[d.weekday()]}s"
    )


# ── Consultants ─────────────────────────────────────────────────────────────


def list_consultants(db: Session, company_id: UUID) -> list[dict[str, Any]]:
    terms = terms_for(db, company_id)
    out = []
    for s in _staff(db, company_id).values():
        if not s["consultant"]:
            continue
        t = terms.get(s["user_id"])
        out.append(
            {
                "user_id": s["user_id"],
                "name": s["name"],
                "available_from": t.available_from.isoformat()
                if t and t.available_from
                else None,
                "available_to": t.available_to.isoformat()
                if t and t.available_to
                else None,
                "weekdays": sorted(int(x) for x in (t.weekdays or [])) if t else [],
                "last_resort": bool(t.last_resort) if t else True,
                "note": t.note if t else None,
                "has_terms": t is not None,
            }
        )
    return sorted(out, key=lambda r: r["name"].lower())


def save_consultant(
    db: Session,
    company_id: UUID,
    user_id: UUID,
    person: UUID,
    *,
    available_from: date | None,
    available_to: date | None,
    weekdays: list[int],
    last_resort: bool,
    note: str | None,
) -> dict[str, Any]:
    s = _staff(db, company_id).get(str(person))
    if s is None or not s["consultant"]:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"That person isn't a consultant (HR employment type Contractor, with a {config.APP_NAME} login).",
        )
    if available_from and available_to and available_to < available_from:
        raise field_error(
            "available_to", "Available until must be on or after Available from."
        )
    days = sorted({int(d) for d in weekdays})
    if any(not 0 <= d <= 6 for d in days):
        raise field_error("weekdays", "Choose weekdays from Monday to Sunday.")
    row = (
        db.query(FacilityConsultantTerms)
        .filter(
            FacilityConsultantTerms.company_id == company_id,
            FacilityConsultantTerms.user_id == person,
        )
        .first()
    )
    if row is None:
        row = FacilityConsultantTerms(company_id=company_id, user_id=person)
        db.add(row)
    row.available_from, row.available_to, row.weekdays = (
        available_from,
        available_to,
        days,
    )
    row.last_resort, row.note, row.updated_by_id = (
        bool(last_resort),
        clean_text(note),
        user_id,
    )
    safe_commit(db)
    return next(
        c for c in list_consultants(db, company_id) if c["user_id"] == str(person)
    )


# ── Day preferences ─────────────────────────────────────────────────────────


def _pref_out(p: FacilityStaffPreference, names: dict[str, str]) -> dict[str, Any]:
    return {
        "id": str(p.id),
        "user_id": str(p.user_id),
        "name": names.get(str(p.user_id), "Former employee"),
        "kind": p.kind,
        "weekday": p.weekday,
        "day": p.day.isoformat() if p.day else None,
        "note": p.note,
    }


def list_preferences(db: Session, company_id: UUID) -> dict[str, Any]:
    staff = _staff(db, company_id)
    names = {k: v["name"] for k, v in staff.items()}
    rows = [
        _pref_out(p, names)
        for p in db.query(FacilityStaffPreference).filter(
            FacilityStaffPreference.company_id == company_id
        )
    ]
    rows.sort(
        key=lambda r: (
            r["name"].lower(),
            9 if r["weekday"] is None else r["weekday"],
            r["day"] or "",
        )
    )
    people = sorted(
        ({"user_id": s["user_id"], "name": s["name"]} for s in staff.values()),
        key=lambda r: r["name"].lower(),
    )
    return {"preferences": rows, "people": people}


def add_preference(
    db: Session,
    company_id: UUID,
    user_id: UUID,
    *,
    person: UUID,
    kind: str,
    weekday: int | None,
    day: date | None,
    note: str | None,
) -> dict[str, Any]:
    if kind not in KINDS:
        raise field_error("kind", "Choose Prefers or Would rather not.")
    if (weekday is None) == (day is None):
        raise field_error("weekday", "Choose a weekday or a date, not both.")
    staff = _staff(db, company_id)
    if str(person) not in staff:
        raise field_error("user_id", "Choose a person from the list.")
    # One preference per person and day: a second one replaces the first.
    row = (
        db.query(FacilityStaffPreference)
        .filter(
            FacilityStaffPreference.company_id == company_id,
            FacilityStaffPreference.user_id == person,
            FacilityStaffPreference.weekday.is_(None)
            if weekday is None
            else FacilityStaffPreference.weekday == weekday,
            FacilityStaffPreference.day.is_(None)
            if day is None
            else FacilityStaffPreference.day == day,
        )
        .first()
    )
    if row is None:
        row = FacilityStaffPreference(
            company_id=company_id,
            user_id=person,
            weekday=weekday,
            day=day,
            created_by_id=user_id,
        )
        db.add(row)
    row.kind, row.note = kind, clean_text(note)
    safe_commit(db)
    return _pref_out(row, {k: v["name"] for k, v in staff.items()})


def delete_preferences(db: Session, company_id: UUID, ids: list[UUID]) -> int:
    n = (
        db.query(FacilityStaffPreference)
        .filter(
            FacilityStaffPreference.company_id == company_id,
            FacilityStaffPreference.id.in_(ids),
        )
        .delete(synchronize_session=False)
    )
    safe_commit(db)
    return n
