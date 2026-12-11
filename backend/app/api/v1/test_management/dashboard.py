"""The per-species colony board, and what is coming due.

The addon materialised one `test.dashboard` row per species so its kanban had
something to render, and a configuration screen with two buttons that deleted
every row and recreated them. A species added after the last press simply did
not appear, and nothing recomputed when an animal died. It is a query.

It also carried `available_test_min_weight_female` as a Char while its male
equivalent was a Float, which is why one of them rendered "0.00" and the other
rendered 0.0.
"""

from datetime import date, timedelta
from uuid import UUID

from sqlalchemy import func
from sqlalchemy.orm import Session

from api.v1.hr.models import Species

from . import derived
from .models import (
    Sex,
    SpeciesPolicy,
    TestSystem,
    VaccineType,
    WeightUnit,
)

# How far ahead "due soon" looks when nobody says otherwise. The addon notified
# at exactly fourteen days out, which is where the number comes from — but as a
# window, so a missed run or a dose recorded thirteen days early still surfaces
# instead of being skipped forever.
DEFAULT_DUE_WINDOW_DAYS = 14

_VACCINE_LABELS = {
    VaccineType.rabies: "Rabies",
    VaccineType.distemper_parvo: "Distemper/Parvo",
}


def species_board(
    db: Session, *, company_id: UUID, on: date | None = None
) -> list[dict]:
    """One row per species that has animals, plus the figures the schedulers
    open this screen for.

    Species with no animals are left out. A board listing every species in the
    catalog at zero is a permanent row of noughts nobody reads.
    """
    reference = on or date.today()

    # One GROUP BY per species and sex, with the figures as filtered
    # aggregates, rather than every animal loaded and counted in Python: the
    # board is the module's landing page, and at 8,031 animals that load was
    # two seconds (Nii, 2026-11-10). Availability and the current weight are
    # the same subqueries the list filters and sorts on.
    alive = derived.alive_clause(reference)
    latest = derived.latest_weight_subquery(company_id)
    query = db.query(
        TestSystem.species_id,
        TestSystem.sex,
        func.count().label("total"),
        func.count().filter(alive).label("alive"),
    ).select_from(TestSystem)
    query, open_study, last_close = derived.join_study_state(query, company_id)
    available = derived.available_clause(open_study, last_close, reference)
    groups = (
        query.outerjoin(latest, latest.c.test_system_id == TestSystem.id)
        .add_columns(
            func.count().filter(available).label("available"),
            # Over the weighed only. An animal nobody has put on a scale has
            # no row in `latest`, so it is counted apart from the range
            # rather than pulling its floor to zero — which is what the
            # addon's "0 – 4.2 kg" was.
            func.min(latest.c.grams).filter(available).label("min_grams"),
            func.max(latest.c.grams).filter(available).label("max_grams"),
            func.count(latest.c.grams).filter(available).label("weighed"),
        )
        .filter(TestSystem.company_id == company_id, TestSystem.is_active.is_(True))
        .group_by(TestSystem.species_id, TestSystem.sex)
        .all()
    )
    if not groups:
        return []

    names = {
        s.id: s.name
        for s in db.query(Species).filter(Species.company_id == company_id).all()
    }
    policies = {
        p.species_id: p
        for p in db.query(SpeciesPolicy).filter(SpeciesPolicy.company_id == company_id)
    }

    by_species: dict[UUID, list] = {}
    for group in groups:
        by_species.setdefault(group.species_id, []).append(group)

    board = []
    for species_id, members in by_species.items():
        policy = policies.get(species_id)
        males = [g for g in members if g.sex == Sex.male]
        females = [g for g in members if g.sex == Sex.female]
        board.append(
            {
                "species_id": species_id,
                # This module's own name for the species when one is set —
                # "Marmoset" over HR's "Non-Human Primate" — else HR's.
                "species_name": (
                    policy.display_name if policy and policy.display_name else None
                )
                or names.get(species_id, "Unknown species"),
                "weight_unit": (
                    policy.weight_unit
                    if policy and policy.weight_unit
                    else WeightUnit.kilograms
                ),
                "total": sum(g.total for g in members),
                "alive": sum(g.alive for g in members),
                "available": sum(g.available for g in members),
                # `num_of_female` is the addon's own field name, kept because
                # the dashboard spec names it; `female` is the same figure
                # under the name the rest of this module uses.
                "male": sum(g.alive for g in males),
                "female": sum(g.alive for g in females),
                "num_of_female": sum(g.alive for g in females),
                "available_male": sum(g.available for g in males),
                "available_female": sum(g.available for g in females),
                **_weight_range("", members),
                **_weight_range("male_", males),
                **_weight_range("female_", females),
                # Surfaced so "nobody has configured this species" does not
                # quietly read as "every animal is ready now" — availability
                # treats a missing policy as no rest period.
                "has_policy": policy is not None,
            }
        )

    board.sort(key=lambda row: row["species_name"])
    return board


def _weight_range(prefix: str, groups: list) -> dict:
    """Min and max current weight over the available animals in the groups
    given, and how many of them the range leaves out because they have never
    been weighed.

    Both None when none of them has ever been weighed — distinct from zero,
    which would read as an animal weighing nothing. The addon returned the
    female range as formatted strings and the male range as floats.
    """
    lows = [g.min_grams for g in groups if g.min_grams is not None]
    highs = [g.max_grams for g in groups if g.max_grams is not None]
    unweighed = sum(g.available - g.weighed for g in groups)
    return {
        f"{prefix}min_weight_grams": min(lows) if lows else None,
        f"{prefix}max_weight_grams": max(highs) if highs else None,
        f"{prefix}unweighed": unweighed,
    }


# ── Due dates ────────────────────────────────────────────────────────────────


def due_soon(
    db: Session,
    *,
    company_id: UUID,
    within_days: int = DEFAULT_DUE_WINDOW_DAYS,
    on: date | None = None,
) -> list[dict]:
    """Everything due on or before `today + within_days`, overdue included.

    A window rather than the addon's exact-day test: it fired only when the gap
    was precisely fourteen days, so a cron that missed a run, or a vaccination
    recorded thirteen days before it came due, meant nobody was ever told.

    Overdue items are included and sort first — they are the ones that matter
    most and an "upcoming" list that hides them is worse than none.
    """
    reference = on or date.today()
    horizon = reference + timedelta(days=within_days)

    live_animals = {
        a.id: a
        for a in db.query(TestSystem).filter(
            TestSystem.company_id == company_id,
            TestSystem.is_active.is_(True),
            derived.alive_clause(reference),
        )
    }
    if not live_animals:
        return []

    items: list[dict] = []

    # Vaccinations — only the latest dose of each type per animal is still
    # outstanding; an earlier one's date was satisfied by the dose that
    # replaced it.
    for vac in derived.current_vaccinations(
        db, company_id=company_id, test_system_ids=list(live_animals)
    ):
        animal = live_animals.get(vac.test_system_id)
        if animal is None or vac.next_due_on is None or vac.next_due_on > horizon:
            continue
        items.append(
            _item(
                animal,
                kind="vaccination",
                label=(
                    vac.vaccine.name
                    if vac.vaccine is not None
                    else _VACCINE_LABELS.get(vac.vaccine_type, "Vaccination")
                ),
                due_on=vac.next_due_on,
                reference=reference,
                record_id=vac.id,
            )
        )

    # No dental here: the users replaced its due date with a plain record date
    # (the users' UPDATES list, 2026-09-14), so there is nothing to fall due.

    # Physicals — derived from the last exam plus the species interval, so an
    # animal that has never been examined has no due date rather than one in
    # the past.
    items.extend(
        _physicals_due(
            db,
            company_id=company_id,
            animals=list(live_animals.values()),
            horizon=horizon,
            reference=reference,
        )
    )

    items.sort(key=lambda i: (i["due_on"], i["test_system_name"]))
    return items


def _physicals_due(
    db: Session,
    *,
    company_id: UUID,
    animals: list[TestSystem],
    horizon: date,
    reference: date,
) -> list[dict]:
    due = derived.physical_due_for(db, company_id=company_id, test_systems=animals)
    by_id = {a.id: a for a in animals}

    items = []
    for animal_id, (_last_on, due_on) in due.items():
        if due_on is None or due_on > horizon:
            continue
        animal = by_id.get(animal_id)
        if animal is None:
            continue
        items.append(
            _item(
                animal,
                kind="physical",
                label="Physical exam",
                due_on=due_on,
                reference=reference,
                record_id=None,
            )
        )
    return items


def _item(
    animal: TestSystem,
    *,
    kind: str,
    label: str,
    due_on: date,
    reference: date,
    record_id: UUID | None,
) -> dict:
    days = (due_on - reference).days
    return {
        "kind": kind,
        "label": label,
        "record_id": record_id,
        "test_system_id": animal.id,
        "test_system_name": animal.name,
        "species_id": animal.species_id,
        "due_on": due_on,
        "days_until_due": days,
        "is_overdue": days < 0,
    }
