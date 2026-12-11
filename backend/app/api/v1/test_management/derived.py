"""Everything about a test system that is computed rather than stored.

The addon stored all of it — `age` as the string "5 yrs 3 mths", `current_weight`
as a float, `is_available` as a boolean rewritten by a cron every minute,
`highest_pain` as a stored char, `physical_due_date` as a stored date. Each one
is a pure function of rows that already exist, and each was therefore capable of
being wrong: a stored figure is only as fresh as the last time something
remembered to recompute it.

Nothing in this module writes. Every function takes the rows it needs and
returns an answer, and every list-shaped one is batched — the colony list asks
these questions about a page of animals at a time, and a per-row query would
make it N+1.

Three of the answers also exist as SQL — `latest_weight_subquery`,
`available_clause` over `study_state_subqueries`, and `next_due_subquery` —
so the list can filter, sort and page in the database and the board can count
with GROUP BY. The Python functions read the same subqueries for the rows they
are given, so each figure still has one source: the Odoo import put 8,031
animals in the colony, and loading all of them to show a page of 25 made the
list a three-second wait and the board two (Nii, 2026-11-10).
"""

from datetime import date
from decimal import Decimal
from uuid import UUID

from dateutil.relativedelta import relativedelta
from sqlalchemy import Date, String, and_, case, cast, func, literal, or_, select
from sqlalchemy.orm import Session

from .models import (
    IntervalUnit,
    PainCategory,
    PhysicalExam,
    SpeciesPolicy,
    StudyAssignment,
    TestSystem,
    Vaccination,
    Weight,
)

GRAMS_PER_KILOGRAM = Decimal("1000")

# Odoo hardcoded twelve months in `_compute_physical_due_date`. It stays the
# fallback for a species whose policy has never been filled in, so behaviour
# without configuration matches what the colony is used to.
DEFAULT_PHYSICAL_INTERVAL_MONTHS = 12

# B < C < D < E. Used to pick the HIGHEST category an animal experienced, which
# is what USDA reporting asks for. The addon's stored `highest_pain` was the
# most FREQUENT one (a Counter's mode) under that same label, while its own
# report used the maximum — two answers to one question.
_PAIN_ORDER = {
    PainCategory.b: 0,
    PainCategory.c: 1,
    PainCategory.d: 2,
    PainCategory.e: 3,
}


# ── Age ──────────────────────────────────────────────────────────────────────


def is_dead(test_system, on: date | None = None) -> bool:
    """Dead once the date of death is reached.

    A date of death in the future (a planned end) leaves the animal living,
    available and on every living list until that day; it was counted dead
    the moment it was saved (QA, 2026-10-12).
    """
    died = test_system.date_of_death
    return died is not None and died <= (on or date.today())


def alive_clause(on: date | None = None):
    """`is_dead`'s opposite, as a query filter on test systems."""
    today = on or date.today()
    return or_(TestSystem.date_of_death.is_(None), TestSystem.date_of_death > today)


def dead_clause(on: date | None = None):
    """`is_dead` as a query filter on test systems: the list's Deceased tab."""
    today = on or date.today()
    return TestSystem.date_of_death <= today


def age_of(date_of_birth: date | None, *, on: date | None = None) -> tuple[int, int]:
    """Whole years and leftover months. Returns (0, 0) for an unknown birth date.

    Callers get numbers, not the addon's pre-formatted "5 yrs 3 mths" string —
    a column of prose cannot be sorted, filtered or totalled, and the phrasing
    belongs to whoever is rendering it.
    """
    if date_of_birth is None:
        return (0, 0)
    reference = on or date.today()
    if reference < date_of_birth:
        return (0, 0)
    delta = relativedelta(reference, date_of_birth)
    return (delta.years, delta.months)


# ── Weight ───────────────────────────────────────────────────────────────────


def to_grams(value: Decimal, unit) -> Decimal:
    from .models import WeightUnit

    return value * GRAMS_PER_KILOGRAM if unit == WeightUnit.kilograms else value


def from_grams(grams: Decimal, unit) -> Decimal:
    """The stored grams rendered back in the unit it was typed in."""
    from .models import WeightUnit

    return grams / GRAMS_PER_KILOGRAM if unit == WeightUnit.kilograms else grams


def latest_weight_subquery(company_id: UUID):
    """(test_system_id, grams): the current weight of every animal in the
    company, as a subquery the list joins to sort by weight and the board
    aggregates into its ranges. An animal never weighed has no row.

    Ordered by (weighed_on DESC, created_at DESC) — NOT by insertion order,
    which is what `weight[-1]` gave the addon. A weight recorded today for last
    Tuesday would otherwise become the animal's "current" weight and stay there.
    """
    ranked = (
        select(
            Weight.test_system_id.label("test_system_id"),
            Weight.grams.label("grams"),
            func.row_number()
            .over(
                partition_by=Weight.test_system_id,
                order_by=(Weight.weighed_on.desc(), Weight.created_at.desc()),
            )
            .label("rank"),
        )
        .where(Weight.company_id == company_id)
        .subquery()
    )
    return (
        select(ranked.c.test_system_id, ranked.c.grams)
        .where(ranked.c.rank == 1)
        .subquery("latest_weight")
    )


def current_weights_for(
    db: Session, *, company_id: UUID, test_system_ids: list[UUID]
) -> dict[UUID, Decimal]:
    """The latest weight per animal, as grams — `latest_weight_subquery` read
    for the animals given. Postgres pushes the id filter inside the window,
    since it partitions on the same column, so a page of 25 costs 25."""
    if not test_system_ids:
        return {}

    latest = latest_weight_subquery(company_id)
    rows = db.query(latest.c.test_system_id, latest.c.grams).filter(
        latest.c.test_system_id.in_(test_system_ids)
    )
    return {row.test_system_id: row.grams for row in rows}


def weight_percent_change_for(
    db: Session, *, company_id: UUID, test_system_ids: list[UUID]
) -> dict[UUID, Decimal]:
    """Percentage change between the two most recent weighings, per animal.

    Derived, like the current weight and for the same reason — it changes every
    time somebody puts the animal on a scale, so a stored figure would be stale
    more often than right.

    Animals with fewer than two weighings are absent from the result rather
    than present at zero: one weighing is a point, not a change, and 0.0%
    reads as "it held its weight", which is a clinical claim nobody made.
    """
    if not test_system_ids:
        return {}

    ranked = (
        db.query(
            Weight.test_system_id.label("test_system_id"),
            Weight.grams.label("grams"),
            func.row_number()
            .over(
                partition_by=Weight.test_system_id,
                order_by=(Weight.weighed_on.desc(), Weight.created_at.desc()),
            )
            .label("rank"),
        )
        .filter(
            Weight.company_id == company_id,
            Weight.test_system_id.in_(test_system_ids),
        )
        .subquery()
    )

    latest: dict[UUID, Decimal] = {}
    previous: dict[UUID, Decimal] = {}
    for row in db.query(ranked.c.test_system_id, ranked.c.grams, ranked.c.rank).filter(
        ranked.c.rank <= 2
    ):
        (latest if row.rank == 1 else previous)[row.test_system_id] = row.grams

    result: dict[UUID, Decimal] = {}
    for animal_id, newest in latest.items():
        older = previous.get(animal_id)
        # A previous weighing of zero cannot happen (the column is checked > 0)
        # but guarding it keeps this from ever dividing by zero.
        if older is None or older == 0:
            continue
        result[animal_id] = ((newest - older) / older * 100).quantize(Decimal("0.01"))
    return result


# ── Availability ─────────────────────────────────────────────────────────────


def _policies_by_species(db: Session, *, company_id: UUID) -> dict[UUID, SpeciesPolicy]:
    rows = db.query(SpeciesPolicy).filter(SpeciesPolicy.company_id == company_id).all()
    return {row.species_id: row for row in rows}


def study_state_subqueries(company_id: UUID):
    """What decides availability, per animal, as two subqueries.

    `open_study` is (test_system_id, study_number) for every animal on a study
    right now — anything still open means it is. `last_close` is
    (test_system_id, closed_on, is_routine_check) for the most recently closed
    assignment, which decides the rest along with whether that study was a
    routine health check (a shorter rest) or a dosing study.

    The list's Available filter, the board's counts and `availability_for`
    all start from these, so "what is this animal's study state" has one
    answer. An animal with two open studies is named by the lower study
    number, so the reason it shows is the same on every read.
    """
    open_study = (
        select(
            StudyAssignment.test_system_id.label("test_system_id"),
            func.min(StudyAssignment.study_number).label("study_number"),
        )
        .where(
            StudyAssignment.company_id == company_id,
            StudyAssignment.closed_on.is_(None),
        )
        .group_by(StudyAssignment.test_system_id)
        .subquery("open_study")
    )
    ranked = (
        select(
            StudyAssignment.test_system_id.label("test_system_id"),
            StudyAssignment.closed_on.label("closed_on"),
            StudyAssignment.is_routine_check.label("is_routine_check"),
            func.row_number()
            .over(
                partition_by=StudyAssignment.test_system_id,
                order_by=(
                    StudyAssignment.closed_on.desc(),
                    StudyAssignment.created_at.desc(),
                ),
            )
            .label("rank"),
        )
        .where(
            StudyAssignment.company_id == company_id,
            StudyAssignment.closed_on.isnot(None),
        )
        .subquery()
    )
    last_close = (
        select(ranked.c.test_system_id, ranked.c.closed_on, ranked.c.is_routine_check)
        .where(ranked.c.rank == 1)
        .subquery("last_close")
    )
    return open_study, last_close


def join_study_state(query, company_id: UUID):
    """Outer-join the study state and the species policy onto a query over
    `TestSystem`, which is what `available_clause` needs. Returns the query
    and the two subqueries to hand that clause."""
    open_study, last_close = study_state_subqueries(company_id)
    query = (
        query.outerjoin(open_study, open_study.c.test_system_id == TestSystem.id)
        .outerjoin(last_close, last_close.c.test_system_id == TestSystem.id)
        .outerjoin(
            SpeciesPolicy,
            and_(
                SpeciesPolicy.company_id == TestSystem.company_id,
                SpeciesPolicy.species_id == TestSystem.species_id,
            ),
        )
    )
    return query, open_study, last_close


def available_clause(open_study, last_close, on: date | None = None):
    """`availability_for`'s yes-or-no as a filter, for a query `join_study_state`
    has prepared. Alive, not archived, on no open study, and either never on
    a study or rested its species' days since the last one closed — the same
    arithmetic as `_rest_days` and the loop below, in SQL."""
    reference = on or date.today()
    rest_days = case(
        (
            last_close.c.is_routine_check.is_(True),
            func.coalesce(SpeciesPolicy.rest_days_after_routine_check, 0),
        ),
        else_=func.coalesce(SpeciesPolicy.rest_days_after_study, 0),
    )
    # Postgres: date - date is a whole number of days.
    days_rested = literal(reference, Date) - last_close.c.closed_on
    return and_(
        alive_clause(reference),
        TestSystem.is_active.is_(True),
        open_study.c.test_system_id.is_(None),
        or_(last_close.c.closed_on.is_(None), days_rested >= rest_days),
    )


def availability_for(
    db: Session,
    *,
    company_id: UUID,
    test_systems: list[TestSystem],
    on: date | None = None,
) -> dict[UUID, tuple[bool, str | None]]:
    """Is each animal free to be put on a study, and if not, why not.

    An animal is available when it is alive, not archived, and either has never
    been on a study or has served its species' rest period since the last one
    closed.

    "Has never been on a study" is the branch the addon got wrong. Its cron
    searched `[('study_record', '!=', False)]`, so an animal with no study
    history was never visited and `is_available` stayed at its `default=False`
    — every newly arrived animal read as unavailable forever.
    """
    reference = on or date.today()
    if not test_systems:
        return {}

    ids = [ts.id for ts in test_systems]
    policies = _policies_by_species(db, company_id=company_id)

    open_study, last_close_sq = study_state_subqueries(company_id)
    open_by_id = {
        row.test_system_id: row.study_number
        for row in db.query(open_study.c.test_system_id, open_study.c.study_number)
        .filter(open_study.c.test_system_id.in_(ids))
        .all()
    }
    last_close = {
        row.test_system_id: (row.closed_on, row.is_routine_check)
        for row in db.query(
            last_close_sq.c.test_system_id,
            last_close_sq.c.closed_on,
            last_close_sq.c.is_routine_check,
        ).filter(last_close_sq.c.test_system_id.in_(ids))
    }

    result: dict[UUID, tuple[bool, str | None]] = {}
    for ts in test_systems:
        if is_dead(ts, on=reference):
            result[ts.id] = (False, "Deceased")
            continue
        if not ts.is_active:
            result[ts.id] = (False, "Archived")
            continue

        study_number = open_by_id.get(ts.id)
        if study_number is not None:
            result[ts.id] = (False, f"On study {study_number}")
            continue

        closed = last_close.get(ts.id)
        if closed is None:
            # Never been on a study. Available.
            result[ts.id] = (True, None)
            continue

        closed_on, was_routine = closed
        policy = policies.get(ts.species_id)
        rest_days = _rest_days(policy, is_routine_check=was_routine)
        days_rested = (reference - closed_on).days
        if days_rested >= rest_days:
            result[ts.id] = (True, None)
        else:
            remaining = rest_days - days_rested
            result[ts.id] = (
                False,
                f"Resting {days_rested} of {rest_days} days · {remaining} to go",
            )

    return result


def _rest_days(policy: SpeciesPolicy | None, *, is_routine_check: bool) -> int:
    """How long this species rests. A missing policy, or a policy with the
    question unanswered, means no rest period — which is the addon's behaviour
    (its Integer fields defaulted to 0). The dashboard surfaces species with no
    policy so "nobody configured this" does not quietly read as "ready now"."""
    if policy is None:
        return 0
    value = (
        policy.rest_days_after_routine_check
        if is_routine_check
        else policy.rest_days_after_study
    )
    return value or 0


# ── Study history roll-ups ───────────────────────────────────────────────────


def highest_pain_category(
    assignments: list[StudyAssignment],
) -> PainCategory | None:
    """The most severe category across the assignments given. None if none of
    them carries one."""
    categories = [a.pain_category for a in assignments if a.pain_category is not None]
    if not categories:
        return None
    return max(categories, key=lambda c: _PAIN_ORDER[c])


def times_dosed(assignments: list[StudyAssignment]) -> int:
    """How many dosing studies this animal has been on.

    Routine health checks are excluded — they are the reason `is_routine_check`
    exists, and counting them would inflate the figure a study director uses to
    decide whether an animal has been used enough.
    """
    return sum(1 for a in assignments if not a.is_routine_check)


# ── Due dates ────────────────────────────────────────────────────────────────


def add_interval(start: date, count: int, unit: IntervalUnit) -> date:
    """Calendar arithmetic, not an approximation.

    The addon converted months and years to weeks (`duration * 4.34524`,
    `* 52.1429`) and added a timedelta, so a twelve-month interval from the
    31st landed a day or two off and drifted further every renewal.
    """
    if unit == IntervalUnit.days:
        return start + relativedelta(days=count)
    if unit == IntervalUnit.weeks:
        return start + relativedelta(weeks=count)
    if unit == IntervalUnit.months:
        return start + relativedelta(months=count)
    return start + relativedelta(years=count)


def physical_due_for(
    db: Session, *, company_id: UUID, test_systems: list[TestSystem]
) -> dict[UUID, tuple[date | None, date | None]]:
    """(last physical, next due) per animal.

    An animal with no physical on record has no due date rather than one in the
    past: it has never been examined, which is a different thing from overdue,
    and the due-date report reads the two differently.
    """
    if not test_systems:
        return {}

    ids = [ts.id for ts in test_systems]
    policies = _policies_by_species(db, company_id=company_id)

    rows = (
        db.query(
            PhysicalExam.test_system_id,
            func.max(PhysicalExam.examined_on).label("last_on"),
        )
        .filter(
            PhysicalExam.company_id == company_id,
            PhysicalExam.test_system_id.in_(ids),
        )
        .group_by(PhysicalExam.test_system_id)
        .all()
    )
    last_by_id = {row.test_system_id: row.last_on for row in rows}

    result: dict[UUID, tuple[date | None, date | None]] = {}
    for ts in test_systems:
        last_on = last_by_id.get(ts.id)
        if last_on is None:
            result[ts.id] = (None, None)
            continue
        policy = policies.get(ts.species_id)
        months = (
            policy.physical_interval_months
            if policy is not None and policy.physical_interval_months
            else DEFAULT_PHYSICAL_INTERVAL_MONTHS
        )
        result[ts.id] = (last_on, last_on + relativedelta(months=months))

    return result


def vaccine_key():
    """What makes two doses the same vaccine: the catalogue row, else the
    addon's type on a row never linked to one. Rows with neither are one
    group, as they were when the tab recorded no vaccine at all."""
    return func.coalesce(
        cast(Vaccination.vaccine_id, String), cast(Vaccination.vaccine_type, String)
    )


def current_vaccinations(
    db: Session, *, company_id: UUID, test_system_ids: list[UUID]
) -> list[Vaccination]:
    """The most recent dose of each vaccine type, per animal.

    Only the latest dose of a type is still "live" — an earlier one's due date
    was satisfied by the dose that followed it. Reading every row instead would
    report a 2025 rabies due date as outstanding on an animal boosted in 2026.
    """
    if not test_system_ids:
        return []

    ranked = (
        db.query(
            Vaccination.id.label("id"),
            func.row_number()
            .over(
                partition_by=(Vaccination.test_system_id, vaccine_key()),
                order_by=(Vaccination.given_on.desc(), Vaccination.created_at.desc()),
            )
            .label("rank"),
        )
        .filter(
            Vaccination.company_id == company_id,
            Vaccination.test_system_id.in_(test_system_ids),
        )
        .subquery()
    )
    live_ids = [row.id for row in db.query(ranked.c.id).filter(ranked.c.rank == 1)]
    if not live_ids:
        return []
    return db.query(Vaccination).filter(Vaccination.id.in_(live_ids)).all()


def next_vaccination_due_for(
    db: Session, *, company_id: UUID, test_system_ids: list[UUID]
) -> dict[UUID, date]:
    """The soonest live vaccination due date per animal, across vaccine types.

    The soonest, not the latest: this is the date that decides whether the
    animal needs attention, and taking the maximum would hide an overdue rabies
    booster behind a distemper shot not due for a year. The addon read
    `rabies_vac[-1].next_date` — the last row inserted, for one vaccine only.
    """
    soonest: dict[UUID, date] = {}
    for vac in current_vaccinations(
        db, company_id=company_id, test_system_ids=test_system_ids
    ):
        if vac.next_due_on is None:
            # A one-off: nothing is coming due.
            continue
        existing = soonest.get(vac.test_system_id)
        if existing is None or vac.next_due_on < existing:
            soonest[vac.test_system_id] = vac.next_due_on
    return soonest


def next_due_subquery(company_id: UUID):
    """(test_system_id, next_due_on): the soonest thing coming due per animal,
    for the list to filter and sort on — the same date `next_vaccination_due_for`
    and `physical_due_for` give the page it shows, as one subquery. An animal
    with nothing due has no row.

    The physical's interval is the species policy's months, twelve when none
    is set, added as calendar months: Postgres clamps the 31st to the end of a
    shorter month exactly as `relativedelta` does.
    """
    ranked = (
        select(
            Vaccination.test_system_id.label("test_system_id"),
            Vaccination.next_due_on.label("next_due_on"),
            func.row_number()
            .over(
                partition_by=(Vaccination.test_system_id, vaccine_key()),
                order_by=(Vaccination.given_on.desc(), Vaccination.created_at.desc()),
            )
            .label("rank"),
        )
        .where(Vaccination.company_id == company_id)
        .subquery()
    )
    vaccinations = (
        select(
            ranked.c.test_system_id,
            func.min(ranked.c.next_due_on).label("due_on"),
        )
        .where(ranked.c.rank == 1)
        .group_by(ranked.c.test_system_id)
        .subquery("vaccination_due")
    )

    last_exam = (
        select(
            PhysicalExam.test_system_id.label("test_system_id"),
            func.max(PhysicalExam.examined_on).label("last_on"),
        )
        .where(PhysicalExam.company_id == company_id)
        .group_by(PhysicalExam.test_system_id)
        .subquery("last_exam")
    )
    months = func.coalesce(
        func.nullif(SpeciesPolicy.physical_interval_months, 0),
        DEFAULT_PHYSICAL_INTERVAL_MONTHS,
    )
    physicals = (
        select(
            last_exam.c.test_system_id,
            cast(last_exam.c.last_on + func.make_interval(0, months), Date).label(
                "due_on"
            ),
        )
        .select_from(
            last_exam.join(
                TestSystem, TestSystem.id == last_exam.c.test_system_id
            ).outerjoin(
                SpeciesPolicy,
                and_(
                    SpeciesPolicy.company_id == company_id,
                    SpeciesPolicy.species_id == TestSystem.species_id,
                ),
            )
        )
        .subquery("physical_due")
    )

    # Either record may be the only one an animal has, hence the full join;
    # LEAST skips the missing side.
    both = vaccinations.outerjoin(
        physicals,
        vaccinations.c.test_system_id == physicals.c.test_system_id,
        full=True,
    )
    return (
        select(
            func.coalesce(
                vaccinations.c.test_system_id, physicals.c.test_system_id
            ).label("test_system_id"),
            func.least(vaccinations.c.due_on, physicals.c.due_on).label("next_due_on"),
        )
        .select_from(both)
        .subquery("next_due")
    )
