"""The animal's health records as lines on its clinical history.

The records themselves are under the animal's Records tab, one table per kind
(`records.py`). The timeline and the clinical-history PDF are the one place
the animal's care is read in order, and left them out, so a vaccination or a
physical exam showed only to whoever opened the right table (user feedback,
2026-11-19). Each record is one line here: what it was, a short reading of it,
who did it, and the case it was entered from when there is one.

Read through `records.list_records`, so nothing is stored twice and the cases
named are only the ones this user may see. Veterinary treatments are not read
here: the history already lists them, with the plans that wrote them.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime, time
from uuid import UUID

from sqlalchemy.orm import Session

from api.v1.test_management.record_types import is_enabled

from ..schemas import TimelineEntry
from . import records
from .cases import Actor


def _join(*parts) -> str | None:
    return " · ".join(str(p) for p in parts if p not in (None, "")) or None


def _name(ref) -> str | None:
    return (ref or {}).get("name") or None


def _exam_reading(row: dict) -> str | None:
    """What an exam found: the abnormal body parts, else that all was normal."""
    answers = [
        ((f.get("part") or {}).get("name") or "", f.get("appearance"))
        for f in row.get("findings") or []
    ]
    reading = None
    if answers:
        abnormal = [name for name, appearance in answers if appearance == "abnormal"]
        reading = f"Abnormal: {', '.join(abnormal)}" if abnormal else "All normal"
    return _join(reading, row.get("comment"))


def _birth_reading(row: dict) -> str | None:
    total = row.get("total_birth")
    return _join(
        f"{total} born" if total is not None else None,
        row.get("sire") and f"Sire {row['sire']}",
        row.get("comment"),
    )


def _titled(label: str, key: str) -> Callable[[dict], str]:
    """ "Procedure: Dental cleaning", or just "Procedure" when it was not said."""
    return lambda row: f"{label}: {row[key]}" if row.get(key) else label


#: kind → (the date field, the title, the detail, the field naming who did it).
_LINES: dict[
    str, tuple[str, Callable[[dict], str], Callable[[dict], str | None], str | None]
] = {
    "temperatures": (
        "taken_on",
        # 39.1, not the column's 39.100.
        lambda r: f"Body temperature {float(r['degrees_c']):g} °C",
        lambda r: _join(r.get("device_reference"), r.get("comment")),
        "recorded_by",
    ),
    "blood-work": (
        "drawn_on",
        lambda r: "Blood collection"
        + (f" {r['quantity_ml']} mL" if r.get("quantity_ml") else ""),
        lambda r: _join(r.get("purpose"), r.get("vein_used"), r.get("comment")),
        "drawn_by",
    ),
    "wormings": (
        "wormed_on",
        _titled("Worming", "medication"),
        lambda r: r.get("comment"),
        "performed_by",
    ),
    "vaccinations": (
        "given_on",
        lambda r: f"Vaccination: {_name(r.get('vaccine')) or 'not named'}",
        lambda r: r.get("comment"),
        "administered_by",
    ),
    "tb-tests": (
        "tested_on",
        lambda r: "TB test",
        lambda r: _join(r.get("medication"), r.get("location"), r.get("comment")),
        "performed_by",
    ),
    "fecal-tests": (
        "tested_on",
        _titled("Fecal test", "result"),
        lambda r: r.get("comments"),
        None,
    ),
    "procedures": (
        "performed_on",
        _titled("Procedure", "procedure_type"),
        lambda r: r.get("reason"),
        "performed_by",
    ),
    "supplementations": (
        "given_on",
        _titled("Supplementation", "supplement_given"),
        lambda r: r.get("comment"),
        None,
    ),
    "notable-events": (
        "occurred_on",
        _titled("Notable event", "notable_event"),
        lambda r: r.get("comments"),
        "recorded_by",
    ),
    "birth-records": ("born_on", lambda r: "Birth record", _birth_reading, None),
    "cage-movements": (
        "moved_on",
        lambda r: "Moved"
        + (f" from {_name(r.get('move_from'))}" if _name(r.get("move_from")) else "")
        + (f" to {_name(r.get('move_to'))}" if _name(r.get("move_to")) else ""),
        lambda r: r.get("reason"),
        None,
    ),
    "physical-exams": (
        "examined_on",
        lambda r: "Physical exam"
        + (" (countersigned)" if r.get("is_reviewed") else ""),
        _exam_reading,
        "examiner",
    ),
    "dental-records": (
        "recorded_on",
        lambda r: "Dental",
        lambda r: _join(r.get("reason"), r.get("comment")),
        None,
    ),
}


def record_entries(
    db: Session, animal_id: UUID, *, company_id: UUID, actor: Actor
) -> list[TimelineEntry]:
    entries: list[TimelineEntry] = []
    for kind in records.kinds():
        line = _LINES.get(kind)
        if line is None or not is_enabled(kind):
            continue
        date_field, title, detail, by = line
        for row in records.list_records(
            db, animal_id, kind, company_id=company_id, actor=actor
        ):
            on = row.get(date_field)
            if not on:
                continue
            case = row.get("case") or {}
            entries.append(
                TimelineEntry(
                    # A record carries a date, not a time: mid-morning, with
                    # the treatments, after the day's weighing.
                    at=datetime.combine(
                        date.fromisoformat(str(on)), time(8, 0), tzinfo=UTC
                    ),
                    kind="record",
                    record_kind=kind,
                    title=title(row),
                    detail=detail(row),
                    actor=_name(row.get(by)) if by else None,
                    case_id=case.get("id"),
                )
            )
    return entries
