"""Context builders for the three Test Management PDF reports.

One `*_pdf_ctx` per report, each returning the plain dict a Jinja2 template
under `app/templates/reports/test_management/` renders. Rendering itself is
`core.report_engine.render_pdf`; the endpoints wrap the bytes with
`pdf_response`.

The reports are the addon's three QWeb ones. The pain category report is the
one that changed most, and for a reason worth stating: the addon computed it
two different ways behind one button. With a start date it counted the highest
category per animal across the studies in range; without one it silently
switched to counting the stored `highest_pain` field, which was the most
FREQUENT category rather than the highest. Two definitions of one figure in one
report. This uses the highest, always.
"""

from __future__ import annotations

from datetime import date as date_type
from datetime import datetime
from uuid import UUID

from sqlalchemy.orm import Session

from api.v1.company.models import Company
from api.v1.hr.models import Species
from core.report_engine import fetch_logo_as_base64

from . import dashboard, derived
from .models import PainCategory, StudyAssignment, TestSystem

_PAIN_LABELS = {
    PainCategory.b: "B",
    PainCategory.c: "C",
    PainCategory.d: "D",
    PainCategory.e: "E",
}


def _company_ctx(db: Session, company_id: UUID) -> dict:
    """The header block every report shares. Same shape as facility's."""
    company = db.query(Company).filter(Company.id == company_id).first()
    if not company:
        return {
            "name": "Company",
            "address": "",
            "tax_id": None,
            "logo_b64": None,
            "primary_color": "#ef5425",
            "date_format": "MM/DD/YYYY",
            "decimal_accuracy": 2,
            "currency": "USD",
        }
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
    return {
        "name": company.company_name or "Company",
        "address": ", ".join(address_parts),
        "tax_id": company.tax_id,
        "logo_b64": fetch_logo_as_base64(company.logo),
        "primary_color": company.primary_color or "#ef5425",
        "date_format": company.date_format or "MM/DD/YYYY",
        "decimal_accuracy": company.decimal_accuracy
        if company.decimal_accuracy is not None
        else 2,
        "currency": getattr(company, "currency", None) or "USD",
    }


def _report(title: str, subtitle: str) -> dict:
    return {
        "title": title,
        "subtitle": subtitle,
        "print_date": datetime.now().strftime("%Y-%m-%d"),
    }


# ── Pain category ────────────────────────────────────────────────────────────


def pain_category_pdf_ctx(
    db: Session,
    *,
    company_id: UUID,
    date_from: date_type | None = None,
    date_to: date_type | None = None,
    species_id: UUID | None = None,
) -> dict:
    """Animals per species per USDA pain category, for the period.

    An animal is counted once, under the HIGHEST category it experienced in the
    period — that is what the regulator asks for, and counting it once per
    study would inflate every figure by however many studies it was on.

    "Not used" counts animals of that species with no study in the period at
    all. The addon counted animals with no study record *ever*, which quietly
    reported a different thing from the rest of the row.
    """
    species_names = {
        s.id: s.name
        for s in db.query(Species).filter(Species.company_id == company_id).all()
        if species_id is None or s.id == species_id
    }

    animals = (
        db.query(TestSystem)
        .filter(TestSystem.company_id == company_id, TestSystem.is_active.is_(True))
        .all()
    )

    query = db.query(StudyAssignment).filter(StudyAssignment.company_id == company_id)
    # Overlap, not containment: a study that starts before the window and closes
    # inside it used the animal during the period and has to count.
    if date_from is not None:
        query = query.filter(
            (StudyAssignment.closed_on.is_(None))
            | (StudyAssignment.closed_on >= date_from)
        )
    if date_to is not None:
        query = query.filter(
            (StudyAssignment.initiated_on.is_(None))
            | (StudyAssignment.initiated_on <= date_to)
        )

    by_animal: dict[UUID, list[StudyAssignment]] = {}
    for assignment in query:
        by_animal.setdefault(assignment.test_system_id, []).append(assignment)

    rows = []
    for species_id, name in sorted(species_names.items(), key=lambda kv: kv[1]):
        members = [a for a in animals if a.species_id == species_id]
        if not members:
            continue

        counts = {category: 0 for category in PainCategory}
        not_used = 0
        for animal in members:
            assignments = by_animal.get(animal.id, [])
            highest = derived.highest_pain_category(assignments)
            if highest is None:
                # Either no study in the period, or studies that recorded no
                # category. Both mean "not counted under a category".
                if not assignments:
                    not_used += 1
                continue
            counts[highest] += 1

        rows.append(
            {
                "species": name,
                "cat_b": counts[PainCategory.b],
                "cat_c": counts[PainCategory.c],
                "cat_d": counts[PainCategory.d],
                "cat_e": counts[PainCategory.e],
                "cat_cde": counts[PainCategory.c]
                + counts[PainCategory.d]
                + counts[PainCategory.e],
                "not_used": not_used,
                "total": len(members),
            }
        )

    return {
        "company": _company_ctx(db, company_id),
        "report": _report(
            "Pain Category Report",
            "Animals by species and highest USDA pain category",
        ),
        "meta": {
            "date_from": date_from,
            "date_to": date_to,
            "species_name": species_names.get(species_id) if species_id else None,
        },
        "rows": rows,
        "totals": {
            key: sum(r[key] for r in rows)
            for key in (
                "cat_b",
                "cat_c",
                "cat_d",
                "cat_e",
                "cat_cde",
                "not_used",
                "total",
            )
        },
        "labels": _PAIN_LABELS,
    }


# ── Due dates ────────────────────────────────────────────────────────────────


def due_dates_pdf_ctx(
    db: Session,
    *,
    company_id: UUID,
    within_days: int = dashboard.DEFAULT_DUE_WINDOW_DAYS,
    kinds: list[str] | None = None,
    species_id: UUID | None = None,
) -> dict:
    """Vaccinations, dental work and physicals coming due, overdue first.

    One report for all three rather than the addon's separate vaccine and
    physical reports: the person printing it is walking the colony with a
    clipboard, and three sheets to carry is three sheets to lose one of.
    `kinds` narrows it when somebody genuinely wants just the vaccinations.
    """
    items = dashboard.due_soon(db, company_id=company_id, within_days=within_days)
    if kinds:
        wanted = set(kinds)
        items = [i for i in items if i["kind"] in wanted]
    if species_id is not None:
        items = [i for i in items if i["species_id"] == species_id]

    species_names = {
        s.id: s.name
        for s in db.query(Species).filter(Species.company_id == company_id).all()
    }
    for item in items:
        item["species_name"] = species_names.get(item["species_id"], "")

    overdue = [i for i in items if i["is_overdue"]]
    return {
        "company": _company_ctx(db, company_id),
        "report": _report(
            "Due Dates",
            "Vaccinations, dental work and physical exams",
        ),
        "meta": {
            "within_days": within_days,
            "kinds": sorted(kinds) if kinds else None,
            "species_name": species_names.get(species_id) if species_id else None,
        },
        "stats": {
            "total": len(items),
            "overdue": len(overdue),
            "upcoming": len(items) - len(overdue),
        },
        "items": items,
    }


# ── Colony census ────────────────────────────────────────────────────────────


def census_pdf_ctx(
    db: Session, *, company_id: UUID, species_id: UUID | None = None
) -> dict:
    """The species board as a sheet, plus the animals behind it.

    The addon had no equivalent — its dashboard was a kanban that could not be
    printed, and the figures a study director quotes in a protocol were
    therefore retyped by hand.
    """
    board = dashboard.species_board(db, company_id=company_id)
    if species_id is not None:
        board = [row for row in board if row["species_id"] == species_id]

    wanted_ids = {row["species_id"] for row in board}
    animals = (
        db.query(TestSystem)
        .filter(
            TestSystem.company_id == company_id,
            TestSystem.is_active.is_(True),
            TestSystem.species_id.in_(wanted_ids),
        )
        .order_by(TestSystem.name)
        .all()
        if wanted_ids
        else []
    )

    listed = derived_rows(db, animals, company_id=company_id)
    return {
        "company": _company_ctx(db, company_id),
        "report": _report("Colony Census", "Animals on hand, by species"),
        "board": board,
        "items": listed,
        "stats": {
            "species": len(board),
            "total": sum(row["total"] for row in board),
            "alive": sum(row["alive"] for row in board),
            "available": sum(row["available"] for row in board),
        },
    }


def derived_rows(
    db: Session, animals: list[TestSystem], *, company_id: UUID
) -> list[dict]:
    """Flatten animals into printable rows, with the derived figures resolved
    in one batched pass rather than per row."""
    if not animals:
        return []

    ids = [a.id for a in animals]
    weights = derived.current_weights_for(
        db, company_id=company_id, test_system_ids=ids
    )
    availability = derived.availability_for(
        db, company_id=company_id, test_systems=animals
    )
    species_names = {
        s.id: s.name
        for s in db.query(Species).filter(Species.company_id == company_id).all()
    }

    rows = []
    for animal in animals:
        years, months = derived.age_of(animal.date_of_birth)
        available, reason = availability.get(animal.id, (False, None))
        grams = weights.get(animal.id)
        rows.append(
            {
                "name": animal.name,
                "species": species_names.get(animal.species_id, ""),
                "strain": animal.strain.name if animal.strain else "",
                "sex": animal.sex.value if animal.sex else "",
                "chip_id": animal.chip_id or "",
                "age": f"{years}y {months}m" if animal.date_of_birth else "",
                # Kilograms on the page: it is what the vet says out loud, and
                # the stored grams would print as 12500 for a 12.5 kg dog.
                "weight_kg": (grams / derived.GRAMS_PER_KILOGRAM) if grams else None,
                "is_available": available,
                "status": reason or "Available",
            }
        )
    return rows
