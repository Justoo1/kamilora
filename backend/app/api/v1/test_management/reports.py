"""The record reports the colony staff asked for (the users' UPDATES list, 2026-09-14).

Odoo's Reports menu had Pain Category and Vaccine Due Date, which the users
said they do not need; the QA round brought them back as their groups'
reports (Vaccination Report Group, Pain Reporting), gated on each group's
right and listed after the rest. They listed ten they do: Body weight, Death, Birth,
Blood collection, Worming, TB, Fecal, Procedures, Veterinary treatment and
Physical — each "per species, with selectable dates". All ten are here, in
the order the users listed them.

Every report is a `ReportSpec`: a key, a title and a builder that returns a
`ReportData` (Study Radar's sheet type, via `report_files`). The one endpoint serves any of them as JSON
(the on-screen preview), CSV, XLSX or PDF from the same rows, so what the
technician sees on screen is what the inspector gets on paper.

Filters are the same for all: a species (none means every species) and a date
range (open ends mean all time). Dates are inclusive at both ends.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from api.v1.hr.models import Species
from api.v1.study_radar.services.reports.base import ReportData, Sheet
from core.report_engine import render_pdf

from . import dashboard, derived, report_contexts
from .models import (
    AnimalProcedure,
    BirthRecord,
    BloodWork,
    FecalTest,
    PhysicalExam,
    SpeciesPolicy,
    TbTest,
    TestSystem,
    VeterinaryTreatment,
    Weight,
    WeightUnit,
    Worming,
)
from .schemas import EXAM_FIELDS
from .services import _species_display, _user_ref

_GRAM = Decimal("0.1")
_KILOGRAM = Decimal("0.001")
_PERCENT = Decimal("0.1")


@dataclass(frozen=True)
class ReportFilters:
    species_id: UUID | None = None
    date_from: date | None = None
    date_to: date | None = None
    #: Days to look ahead, for a report of what is coming due. None means
    #: the Overview's window.
    within_days: int | None = None

    def check(self) -> None:
        if (
            self.date_from is not None
            and self.date_to is not None
            and self.date_to < self.date_from
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="The end date is before the start date.",
            )

    def preamble(self, species_name: str | None) -> list[str]:
        """What the report is OF, printed above the table and kept in the
        spreadsheet: a filed sheet with no filters on it cannot be re-read."""
        lines = [f"Species: {species_name}" if species_name else "Species: all"]
        if self.date_from and self.date_to:
            lines.append(
                f"Dates: {self.date_from.isoformat()} to {self.date_to.isoformat()}"
            )
        elif self.date_from:
            lines.append(f"Dates: from {self.date_from.isoformat()}")
        elif self.date_to:
            lines.append(f"Dates: up to {self.date_to.isoformat()}")
        else:
            lines.append("Dates: all")
        return lines


@dataclass(frozen=True)
class ReportSpec:
    key: str
    title: str
    description: str
    build: Callable[[Session, UUID, ReportFilters], ReportData]
    #: Whether the date range means anything for this report. The census is
    #: a snapshot of today; dates on it would be a question with no answer.
    dates: bool = True
    #: A report with a designed PDF of its own, instead of the plain grid the
    #: others get. Takes the same arguments as `build`, returns the bytes.
    pdf: Callable[[Session, UUID, ReportFilters], bytes] | None = None
    #: Where the Reports page files its card: "colony", "health" or "group".
    section: str = "health"
    #: The right needed to list and open it: `read` for the users' reports,
    #: the group's own right for Odoo's two.
    permission: str = "read"
    #: The group that carries `permission`, named to anyone without it.
    group: str | None = None
    #: A look-ahead in days instead of a date range: what is coming due.
    window: bool = False


# ── Shared lookups ───────────────────────────────────────────────────────────


def _species_name(
    db: Session, *, company_id: UUID, species_id: UUID | None
) -> str | None:
    """The filter's species under this module's name for it, or None for all.
    A species from another company is a 404, like every other foreign id."""
    if species_id is None:
        return None
    species = (
        db.query(Species)
        .filter(Species.id == species_id, Species.company_id == company_id)
        .first()
    )
    if species is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Species not found"
        )
    policy = (
        db.query(SpeciesPolicy)
        .filter(
            SpeciesPolicy.company_id == company_id,
            SpeciesPolicy.species_id == species_id,
        )
        .first()
    )
    return (
        policy.display_name if policy and policy.display_name else None
    ) or species.name


def _label(animal: TestSystem, policies: dict[UUID, SpeciesPolicy]) -> str:
    policy = policies.get(animal.species_id)
    if policy is not None and policy.display_name:
        return policy.display_name
    return animal.species.name if animal.species else ""


def _sex(animal: TestSystem) -> str:
    return animal.sex.value.capitalize() if animal.sex else ""


def _animals_query(db: Session, *, company_id: UUID, filters: ReportFilters):
    query = db.query(TestSystem).filter(TestSystem.company_id == company_id)
    if filters.species_id is not None:
        query = query.filter(TestSystem.species_id == filters.species_id)
    return query


def _in_range(value: date | None, filters: ReportFilters) -> bool:
    if value is None:
        return False
    if filters.date_from is not None and value < filters.date_from:
        return False
    return filters.date_to is None or value <= filters.date_to


def _age_text(date_of_birth: date | None, *, on: date | None) -> str:
    if date_of_birth is None:
        return ""
    years, months = derived.age_of(date_of_birth, on=on)
    return f"{years} yrs {months} mths"


# ── Body weight ──────────────────────────────────────────────────────────────

WEIGHINGS_HEADERS = [
    "Date",
    "ID Number",
    "Species",
    "Sex",
    "Weight (g)",
    "Weight (kg)",
    "Change (g)",
    "Change %",
    "BCS",
    "Scale",
    "Comment",
    "Performed By",
]


def _weight_in_unit(grams: Decimal, unit: WeightUnit) -> Decimal:
    if unit == WeightUnit.grams:
        return grams.quantize(_GRAM)
    return (grams / 1000).quantize(_KILOGRAM)


def body_weight(db: Session, company_id: UUID, filters: ReportFilters) -> ReportData:
    """Two sheets, because the users asked for the report two ways (decision 7).

    "Weighings" is one row per weighing with the change from the one before,
    the way the Weight tab shows it. "By date" is animals down the side and
    weighing days across, in each species' own unit, which is the sheet that
    gets printed and pinned up.

    The change is against the previous weighing of the animal whatever the
    date filter: a report from March must not show March's first weighing as
    if the animal had never been weighed before.
    """
    filters.check()
    species_name = _species_name(
        db, company_id=company_id, species_id=filters.species_id
    )
    policies = _species_display(db, company_id=company_id)
    animals = (
        _animals_query(db, company_id=company_id, filters=filters)
        .order_by(TestSystem.name)
        .all()
    )
    by_animal = {a.id: a for a in animals}

    weights = (
        db.query(Weight)
        .filter(
            Weight.company_id == company_id,
            Weight.test_system_id.in_(list(by_animal)),
        )
        .order_by(Weight.test_system_id, Weight.weighed_on, Weight.created_at)
        .all()
        if by_animal
        else []
    )

    rows: list[list[Any]] = []
    matrix: dict[UUID, dict[date, Decimal]] = {}
    previous: dict[UUID, Weight] = {}
    for weight in weights:
        animal = by_animal[weight.test_system_id]
        last = previous.get(animal.id)
        previous[animal.id] = weight
        if not _in_range(weight.weighed_on, filters):
            continue

        change_g = change_pct = None
        if last is not None:
            change_g = (weight.grams - last.grams).quantize(_GRAM)
            if last.grams:
                change_pct = ((weight.grams - last.grams) / last.grams * 100).quantize(
                    _PERCENT
                )
        performed_by = _user_ref(weight.recorded_by)
        rows.append(
            [
                weight.weighed_on,
                animal.name,
                _label(animal, policies),
                _sex(animal),
                weight.grams.quantize(_GRAM),
                (weight.grams / 1000).quantize(_KILOGRAM),
                change_g,
                change_pct,
                weight.bcs_score,
                weight.scale_reference,
                weight.comment,
                performed_by.name if performed_by else None,
            ]
        )
        # The last weighing of a day wins the cell; the Weighings sheet has
        # them all.
        matrix.setdefault(animal.id, {})[weight.weighed_on] = weight.grams

    rows.sort(key=lambda r: (r[1], r[0]))

    days = sorted({day for cells in matrix.values() for day in cells})
    by_date_rows: list[list[Any]] = []
    for animal in animals:
        cells = matrix.get(animal.id)
        if not cells:
            continue
        unit = (
            policies[animal.species_id].weight_unit
            if animal.species_id in policies and policies[animal.species_id].weight_unit
            else WeightUnit.kilograms
        )
        by_date_rows.append(
            [
                animal.name,
                _label(animal, policies),
                "g" if unit == WeightUnit.grams else "kg",
                *[
                    _weight_in_unit(cells[day], unit) if day in cells else None
                    for day in days
                ],
            ]
        )

    preamble = filters.preamble(species_name)
    return ReportData(
        title="Body Weight Report",
        sheets=[
            Sheet(
                name="Weighings",
                headers=WEIGHINGS_HEADERS,
                rows=rows,
                preamble=preamble,
            ),
            Sheet(
                name="By date",
                headers=[
                    "ID Number",
                    "Species",
                    "Unit",
                    *[d.isoformat() for d in days],
                ],
                rows=by_date_rows,
                preamble=preamble,
            ),
        ],
    )


# ── Deaths ───────────────────────────────────────────────────────────────────

DEATHS_HEADERS = [
    "Date of Death",
    "ID Number",
    "Species",
    "Strain",
    "Sex",
    "Date of Birth",
    "Age at Death",
    "Chip ID",
    "Location",
    "Status",
    "Additional Notes",
]


def deaths(db: Session, company_id: UUID, filters: ReportFilters) -> ReportData:
    """Animals whose date of death falls in the range, archived or not — a
    dead animal is usually archived, and leaving it out would empty the report.

    No cause-of-death column yet: the animal has no such field (decision 6).
    The notes column is where staff have been writing it.
    """
    filters.check()
    species_name = _species_name(
        db, company_id=company_id, species_id=filters.species_id
    )
    policies = _species_display(db, company_id=company_id)
    # A date of death still to come is not a death yet.
    query = _animals_query(db, company_id=company_id, filters=filters).filter(
        TestSystem.date_of_death.isnot(None),
        TestSystem.date_of_death <= date.today(),
    )
    if filters.date_from is not None:
        query = query.filter(TestSystem.date_of_death >= filters.date_from)
    if filters.date_to is not None:
        query = query.filter(TestSystem.date_of_death <= filters.date_to)
    animals = query.order_by(TestSystem.date_of_death, TestSystem.name).all()

    rows = [
        [
            a.date_of_death,
            a.name,
            _label(a, policies),
            a.strain.name if a.strain else None,
            _sex(a),
            a.date_of_birth,
            _age_text(a.date_of_birth, on=a.date_of_death),
            a.chip_id,
            a.location.name if a.location else None,
            a.status.name if a.status else None,
            a.additional_notes,
        ]
        for a in animals
    ]
    return ReportData(
        title="Death Records",
        sheets=[
            Sheet(
                name="Deaths",
                headers=DEATHS_HEADERS,
                rows=rows,
                preamble=filters.preamble(species_name),
            )
        ],
    )


# ── Births ───────────────────────────────────────────────────────────────────

BIRTHS_HEADERS = [
    "Date",
    "Dam",
    "Species",
    "Sire",
    "Total Birth",
    "Number",
    "Born Stillborn",
    "Found Dead",
    "Euthanized",
    "Comment",
]


def births(db: Session, company_id: UUID, filters: ReportFilters) -> ReportData:
    """One row per birth record, under the dam it was recorded on."""
    filters.check()
    species_name = _species_name(
        db, company_id=company_id, species_id=filters.species_id
    )
    policies = _species_display(db, company_id=company_id)
    query = (
        db.query(BirthRecord)
        .join(TestSystem, TestSystem.id == BirthRecord.test_system_id)
        .filter(BirthRecord.company_id == company_id)
    )
    if filters.species_id is not None:
        query = query.filter(TestSystem.species_id == filters.species_id)
    if filters.date_from is not None:
        query = query.filter(BirthRecord.born_on >= filters.date_from)
    if filters.date_to is not None:
        query = query.filter(BirthRecord.born_on <= filters.date_to)
    records = query.order_by(BirthRecord.born_on, TestSystem.name).all()

    rows = [
        [
            r.born_on,
            r.test_system.name,
            _label(r.test_system, policies),
            r.sire,
            r.total_birth,
            r.number,
            _yes_no(r.born_stillborn),
            r.found_dead,
            r.euthanized,
            r.comment,
        ]
        for r in records
    ]
    return ReportData(
        title="Birth Records",
        sheets=[
            Sheet(
                name="Births",
                headers=BIRTHS_HEADERS,
                rows=rows,
                preamble=filters.preamble(species_name),
            )
        ],
    )


# ── The per-tab reports ──────────────────────────────────────────────────────
#
# Seven of the ten are a record tab as a sheet: every row of that tab, across
# the colony, for the species and dates picked. They share one builder; what
# differs is the table, its date column and how a row becomes cells.


def _who(user) -> str | None:
    ref = _user_ref(user)
    return ref.name if ref else None


def _yes_no(value: bool | None) -> str | None:
    return None if value is None else ("Yes" if value else "No")


def _records(
    db: Session, model, date_column, *, company_id: UUID, filters: ReportFilters
):
    """Rows of one record table joined to their animal, oldest first."""
    query = (
        db.query(model)
        .join(TestSystem, TestSystem.id == model.test_system_id)
        .filter(model.company_id == company_id)
    )
    if filters.species_id is not None:
        query = query.filter(TestSystem.species_id == filters.species_id)
    if filters.date_from is not None:
        query = query.filter(date_column >= filters.date_from)
    if filters.date_to is not None:
        query = query.filter(date_column <= filters.date_to)
    return query.order_by(date_column, TestSystem.name).all()


def _tab_report(
    *,
    title: str,
    sheet: str,
    headers: list[str],
    model,
    date_column,
    cells: Callable[[Any], list[Any]],
) -> Callable[[Session, UUID, ReportFilters], ReportData]:
    """A builder for one record tab: Date · ID Number · Species, then the
    tab's own columns in the order the tab shows them."""

    def build(db: Session, company_id: UUID, filters: ReportFilters) -> ReportData:
        filters.check()
        species_name = _species_name(
            db, company_id=company_id, species_id=filters.species_id
        )
        policies = _species_display(db, company_id=company_id)
        rows = [
            [
                getattr(record, date_column.key),
                record.test_system.name,
                _label(record.test_system, policies),
                *cells(record),
            ]
            for record in _records(
                db, model, date_column, company_id=company_id, filters=filters
            )
        ]
        return ReportData(
            title=title,
            sheets=[
                Sheet(
                    name=sheet,
                    headers=["Date", "ID Number", "Species", *headers],
                    rows=rows,
                    preamble=filters.preamble(species_name),
                )
            ],
        )

    return build


def _duration(record: Worming) -> str | None:
    if record.duration_count is None:
        return None
    unit = record.duration_unit.value if record.duration_unit else ""
    return f"{record.duration_count} {unit}".strip()


def _readings_at(record: TbTest, hours: int) -> str | None:
    """The TB tab's cell: each line's Observation · Grading, lines joined
    with semicolons."""
    lines = [
        " · ".join(part for part in (r.observation, r.grading) if part)
        for r in record.readings
        if r.hours == hours
    ]
    return "; ".join(line for line in lines if line) or None


blood_collection = _tab_report(
    title="Blood Collection Report",
    sheet="Blood collection",
    headers=["Quantity (ml)", "Vein Used", "Purpose", "Comment", "Drawn By"],
    model=BloodWork,
    date_column=BloodWork.drawn_on,
    cells=lambda r: [
        r.quantity_ml,
        r.vein_used,
        r.purpose,
        r.comment,
        _who(r.drawn_by),
    ],
)

worming = _tab_report(
    title="Worming Report",
    sheet="Worming",
    headers=["Medication", "Duration", "Comment", "Performed By"],
    model=Worming,
    date_column=Worming.wormed_on,
    cells=lambda r: [r.medication, _duration(r), r.comment, _who(r.performed_by)],
)

tb_testing = _tab_report(
    title="TB Testing Report",
    sheet="TB testing",
    headers=[
        "TB Medication",
        "Lot Number",
        "Expiration",
        "Dose",
        "Location",
        "24 Hours",
        "48 Hours",
        "72 Hours",
        "Comment",
        "Performed By",
    ],
    model=TbTest,
    date_column=TbTest.tested_on,
    cells=lambda r: [
        r.medication,
        r.lot_number,
        r.expiration_date,
        r.dose,
        r.location,
        _readings_at(r, 24),
        _readings_at(r, 48),
        _readings_at(r, 72),
        r.comment,
        _who(r.performed_by),
    ],
)

fecal = _tab_report(
    title="Fecal Report",
    sheet="Fecal",
    headers=["Result", "Comments"],
    model=FecalTest,
    date_column=FecalTest.tested_on,
    cells=lambda r: [r.result.capitalize() if r.result else None, r.comments],
)

procedures = _tab_report(
    title="Procedures Report",
    sheet="Procedures",
    headers=["Procedure Type", "Reason", "Performed By"],
    model=AnimalProcedure,
    date_column=AnimalProcedure.performed_on,
    # The catalogue's name when picked from it; else what was typed, which is
    # what the Odoo import and the pre-catalogue rows carry.
    cells=lambda r: [
        r.procedure_type_ref.name if r.procedure_type_ref else r.procedure_type,
        r.reason,
        _who(r.performed_by),
    ],
)

veterinary_treatment = _tab_report(
    title="Veterinary Treatment Report",
    sheet="Veterinary treatment",
    headers=["Prescribed", "Frequency", "Reason", "Comment", "Treated By"],
    model=VeterinaryTreatment,
    date_column=VeterinaryTreatment.treated_on,
    cells=lambda r: [
        r.prescribed,
        r.frequency,
        r.reason,
        r.comment,
        _who(r.treated_by),
    ],
)


EXAMS_HEADERS = [
    "Date",
    "ID Number",
    "Species",
    "Examined and Recorded By",
    "Assisted By",
    "Reviewed By",
    "Reviewed Date",
    "Body Condition",
    "Mucous Membrane",
    "Hydration",
    "Heart Rate",
    "Respiratory Rate",
    "Integumentary",
    "Face",
    "Ears",
    "Eyes",
    "Respiratory System",
    "Cardiovascular System",
    "Lymph Nodes",
    "Abdominal Palpation",
    "Musculoskeletal",
    "Reproductive System",
    "Comment",
]


def _exam_value(value: Any) -> Any:
    """A select as the form shows it ("Pink", "Abnormal"); numbers as they are."""
    return value.capitalize() if isinstance(value, str) and value.isalpha() else value


def physical(db: Session, company_id: UUID, filters: ReportFilters) -> ReportData:
    """One row per exam, with every field of the exam form (Nii,
    2026-10-09)."""
    filters.check()
    species_name = _species_name(
        db, company_id=company_id, species_id=filters.species_id
    )
    policies = _species_display(db, company_id=company_id)
    exams = _records(
        db,
        PhysicalExam,
        PhysicalExam.examined_on,
        company_id=company_id,
        filters=filters,
    )

    exam_rows: list[list[Any]] = []
    for exam in exams:
        exam_rows.append(
            [
                exam.examined_on,
                exam.test_system.name,
                _label(exam.test_system, policies),
                _who(exam.examiner),
                _who(exam.assisted_by),
                _who(exam.reviewed_by),
                exam.reviewed_on,
                *[_exam_value(getattr(exam, field)) for field in EXAM_FIELDS],
                exam.comment,
            ]
        )

    preamble = filters.preamble(species_name)
    return ReportData(
        title="Physical Exam Report",
        sheets=[
            Sheet(
                name="Exams", headers=EXAMS_HEADERS, rows=exam_rows, preamble=preamble
            ),
        ],
    )


# ── Colony census ────────────────────────────────────────────────────────────

BOARD_HEADERS = [
    "Species",
    "Alive",
    "Male",
    "Female",
    "Available",
    "Available Male",
    "Available Female",
    "Rest Policy",
]
ANIMALS_HEADERS = [
    "ID Number",
    "Species",
    "Strain",
    "Sex",
    "Chip ID",
    "Age",
    "Weight (kg)",
    "Status",
]


def census(db: Session, company_id: UUID, filters: ReportFilters) -> ReportData:
    """The species board as a sheet, plus the animals behind it — the same
    figures the Overview shows, in a form that can be filed. Dates do not
    apply: it is a snapshot of today."""
    species_name = _species_name(
        db, company_id=company_id, species_id=filters.species_id
    )
    board = dashboard.species_board(db, company_id=company_id)
    if filters.species_id is not None:
        board = [row for row in board if row["species_id"] == filters.species_id]
    wanted = {row["species_id"] for row in board}
    animals = (
        db.query(TestSystem)
        .filter(
            TestSystem.company_id == company_id,
            TestSystem.is_active.is_(True),
            TestSystem.species_id.in_(wanted),
        )
        .order_by(TestSystem.name)
        .all()
        if wanted
        else []
    )
    listed = report_contexts.derived_rows(db, animals, company_id=company_id)
    preamble = [f"Species: {species_name}" if species_name else "Species: all"]
    return ReportData(
        title="Colony Census",
        sheets=[
            Sheet(
                name="By species",
                headers=BOARD_HEADERS,
                rows=[
                    [
                        row["species_name"],
                        row["alive"],
                        row["male"],
                        row["female"],
                        row["available"],
                        row["available_male"],
                        row["available_female"],
                        "set" if row["has_policy"] else "none",
                    ]
                    for row in board
                ],
                preamble=preamble,
            ),
            Sheet(
                name="Animals",
                headers=ANIMALS_HEADERS,
                rows=[
                    [
                        item["name"],
                        item["species"],
                        item["strain"] or None,
                        item["sex"].capitalize() if item["sex"] else None,
                        item["chip_id"] or None,
                        item["age"] or None,
                        round(item["weight_kg"], 2)
                        if item["weight_kg"] is not None
                        else None,
                        item["status"],
                    ]
                    for item in listed
                ],
                preamble=preamble,
            ),
        ],
    )


def census_pdf(db: Session, company_id: UUID, filters: ReportFilters) -> bytes:
    """The census keeps its designed sheet — stat boxes, board, animal list —
    rather than the plain grid."""
    ctx = report_contexts.census_pdf_ctx(
        db, company_id=company_id, species_id=filters.species_id
    )
    return render_pdf("test_management/census.html", ctx)


# ── Odoo's group reports ─────────────────────────────────────────────────────

DUE_HEADERS = ["ID Number", "Species", "Due", "Date", "Days", "Status"]


def _window(filters: ReportFilters) -> int:
    if filters.within_days is None:
        return dashboard.DEFAULT_DUE_WINDOW_DAYS
    return filters.within_days


def due_dates(db: Session, company_id: UUID, filters: ReportFilters) -> ReportData:
    """Odoo's Vaccine Due Date, for the Vaccination Report Group: what falls
    due within the look-ahead, overdue first. The rows of the designed PDF."""
    species_name = _species_name(
        db, company_id=company_id, species_id=filters.species_id
    )
    ctx = report_contexts.due_dates_pdf_ctx(
        db,
        company_id=company_id,
        within_days=_window(filters),
        species_id=filters.species_id,
    )
    return ReportData(
        title="Due Dates",
        sheets=[
            Sheet(
                name="Due",
                headers=DUE_HEADERS,
                rows=[
                    [
                        item["test_system_name"],
                        item["species_name"] or None,
                        item["label"],
                        item["due_on"],
                        item["days_until_due"],
                        "Overdue" if item["is_overdue"] else "Due",
                    ]
                    for item in ctx["items"]
                ],
                preamble=[
                    f"Species: {species_name}" if species_name else "Species: all",
                    f"Looking ahead: {_window(filters)} days, and anything overdue",
                ],
            )
        ],
    )


def due_dates_pdf(db: Session, company_id: UUID, filters: ReportFilters) -> bytes:
    """The sheet to carry round the colony: stat boxes, then the list."""
    ctx = report_contexts.due_dates_pdf_ctx(
        db,
        company_id=company_id,
        within_days=_window(filters),
        species_id=filters.species_id,
    )
    return render_pdf("test_management/due_dates.html", ctx)


PAIN_HEADERS = [
    "Species",
    "Category B",
    "Category C",
    "Category D",
    "Category E",
    "C+D+E",
    "Not used",
    "Total",
]
_PAIN_KEYS = ("cat_b", "cat_c", "cat_d", "cat_e", "cat_cde", "not_used", "total")


def pain_category(db: Session, company_id: UUID, filters: ReportFilters) -> ReportData:
    """Odoo's Pain category, for Pain Reporting: each species' animals under
    the highest USDA category they had in the period, counted once. The
    figures the USDA annual report asks for."""
    species_name = _species_name(
        db, company_id=company_id, species_id=filters.species_id
    )
    ctx = report_contexts.pain_category_pdf_ctx(
        db,
        company_id=company_id,
        date_from=filters.date_from,
        date_to=filters.date_to,
        species_id=filters.species_id,
    )
    rows = [[row["species"], *(row[k] for k in _PAIN_KEYS)] for row in ctx["rows"]]
    # The PDF's totals line, when there is more than one species to add up.
    if len(rows) > 1:
        rows.append(["All species", *(ctx["totals"][k] for k in _PAIN_KEYS)])
    return ReportData(
        title="Pain Category Report",
        sheets=[
            Sheet(
                name="By species",
                headers=PAIN_HEADERS,
                rows=rows,
                preamble=filters.preamble(species_name),
            )
        ],
    )


def pain_category_pdf(db: Session, company_id: UUID, filters: ReportFilters) -> bytes:
    ctx = report_contexts.pain_category_pdf_ctx(
        db,
        company_id=company_id,
        date_from=filters.date_from,
        date_to=filters.date_to,
        species_id=filters.species_id,
    )
    return render_pdf("test_management/pain_category.html", ctx)


# ── Catalogue ────────────────────────────────────────────────────────────────

REPORTS: dict[str, ReportSpec] = {
    spec.key: spec
    for spec in (
        ReportSpec(
            key="body-weight",
            section="colony",
            title="Body Weight Report",
            description="Every weighing in the period, with the change from the one before, and the same weights as animals by date.",
            build=body_weight,
        ),
        ReportSpec(
            key="deaths",
            section="colony",
            title="Death Records",
            description="Animals that died in the period, with their age at death.",
            build=deaths,
        ),
        ReportSpec(
            key="births",
            section="colony",
            title="Birth Records",
            description="Births recorded in the period, under the dam.",
            build=births,
        ),
        ReportSpec(
            key="blood-collection",
            title="Blood Collection Report",
            description="Every blood draw in the period: quantity, vein, purpose.",
            build=blood_collection,
        ),
        ReportSpec(
            key="worming",
            title="Worming Report",
            description="Every worming in the period, with the medication and duration.",
            build=worming,
        ),
        ReportSpec(
            key="tb-testing",
            title="TB Testing Report",
            description="Every TB test in the period, with the readings at 24, 48 and 72 hours.",
            build=tb_testing,
        ),
        ReportSpec(
            key="fecal",
            title="Fecal Report",
            description="Every fecal test in the period, with its result.",
            build=fecal,
        ),
        ReportSpec(
            key="procedures",
            title="Procedures Report",
            description="Every procedure in the period, by type.",
            build=procedures,
        ),
        ReportSpec(
            key="veterinary-treatment",
            title="Veterinary Treatment Report",
            description="Every treatment in the period: prescribed, frequency, reason.",
            build=veterinary_treatment,
        ),
        ReportSpec(
            key="physical",
            title="Physical Exam Report",
            description="Every physical exam in the period, one row each, with every field of the exam form and who countersigned it.",
            build=physical,
        ),
        ReportSpec(
            key="census",
            section="colony",
            title="Colony Census",
            description="Animals on hand by species — the Overview board as a sheet, with the animals behind it. A snapshot of today.",
            build=census,
            dates=False,
            pdf=census_pdf,
        ),
        ReportSpec(
            key="due-dates",
            section="group",
            title="Due Dates",
            description="Vaccinations and physical exams coming due, overdue first: one sheet to take round the colony.",
            build=due_dates,
            dates=False,
            window=True,
            pdf=due_dates_pdf,
            permission="report_due_dates",
            group="Vaccination Report Group",
        ),
        ReportSpec(
            key="pain-category",
            section="group",
            title="Pain Category",
            description="Animals per species per USDA pain category, counted once each under the highest they had in the period.",
            build=pain_category,
            pdf=pain_category_pdf,
            permission="report_pain",
            group="Pain Reporting group",
        ),
    )
}


def spec_for(key: str) -> ReportSpec:
    spec = REPORTS.get(key)
    if spec is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Report not found"
        )
    return spec


def json_cell(value: Any) -> Any:
    """What a cell becomes on the wire for the preview: ISO dates, plain
    numbers, text. The renderers get the typed values."""
    if value is None or isinstance(value, bool | int | float | str):
        return value
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, date):
        return value.isoformat()
    return str(value)
