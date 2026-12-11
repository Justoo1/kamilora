"""Test Management service layer — the colony and its configuration.

Two rules run through all of it:

1. **A referenced row is validated against the caller's company, always.** An
   FK alone is not tenancy: Postgres will happily accept a species id belonging
   to another tenant, and the row then reads back with that tenant's name on
   it. Every `*_id` a client can send goes through one of the `_resolve_*`
   helpers below.

2. **Nothing derived is written.** Age, current weight, availability, times
   dosed, highest pain category and physical due dates are all computed on read
   (see `derived.py`). The one exception is `Vaccination.next_due_on`, which is
   a pure function of three columns on its own row and is recomputed here on
   every write of any of them — see `vaccinations.py`.
"""

import re
from datetime import date, timedelta
from decimal import Decimal
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import Date, String, case, cast, func, literal, or_
from sqlalchemy.orm import Query, Session

from api.v1.hr.models import Species
from api.v1.partners.models import Partner
from api.v1.products.models import ProductTemplate
from api.v1.sequences import services as sequences_services
from api.v1.study_radar.models import Study as RadarStudy
from api.v1.substance_tracker.domain.custody import SubstanceKind
from api.v1.substance_tracker.models import Substance
from api.v1.users.models import User
from core.config import config
from core.db import safe_commit
from core.search import ilike_any
from core.sorting import parse_sort
from core.validators import (
    FieldValueError,
    check_date_order,
    check_not_future,
    company_today,
    field_error,
)

from . import audit, derived
from .models import (
    AnimalProcedure,
    ColonyStatus,
    ExamPart,
    Location,
    ProcedureType,
    SpeciesPolicy,
    Strain,
    StudyAssignment,
    SubstanceType,
    Temperature,
    TestSystem,
    Vaccination,
    Vaccine,
    VaccineType,
    Weight,
    WeightUnit,
)
from .schemas import (
    MIN_CHIP_ID_LENGTH,
    ColonyStatusCreate,
    ColonyStatusResponse,
    ColonyStatusUpdate,
    ExamPartCreate,
    ExamPartResponse,
    ExamPartUpdate,
    LocationCreate,
    LocationResponse,
    LocationUpdate,
    NamedRef,
    ProcedureTypeCreate,
    ProcedureTypeResponse,
    ProcedureTypeUpdate,
    ProductOption,
    SpeciesPolicyResponse,
    SpeciesPolicyUpsert,
    StrainCreate,
    StrainResponse,
    StrainUpdate,
    StudyAssignmentCreate,
    StudyAssignmentResponse,
    StudyAssignmentUpdate,
    StudyOption,
    SubstanceOption,
    TemperatureCreate,
    TemperatureResponse,
    TemperatureUpdate,
    TestSystemCreate,
    TestSystemListItem,
    TestSystemProductUpdate,
    TestSystemResponse,
    TestSystemUpdate,
    VaccineCreate,
    VaccineResponse,
    VaccineUpdate,
    WeightCreate,
    WeightResponse,
    WeightUpdate,
)


def _not_found(label: str):
    raise HTTPException(
        status_code=status.HTTP_404_NOT_FOUND, detail=f"{label} not found"
    )


def _invalid(message: str):
    raise HTTPException(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=message
    )


def _conflict(message: str):
    raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=message)


def _forbidden(message: str):
    raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=message)


def check_not_before_birth(
    db: Session, test_system: TestSystem, *dates: date | None, company_id: UUID
) -> None:
    """Refuse a line dated before the animal was born.

    Nothing can happen to an animal before its birth, so a weighing or a
    vaccination dated earlier is a typing error (QA, 2026-10-12). The pickers
    grey those dates out; this is the same rule for anything that reaches the
    API another way. An animal with no date of birth recorded has no limit.
    """
    born = test_system.date_of_birth
    if born is None:
        return
    for value in dates:
        if value is not None and value < born:
            _invalid(
                f"The date is before {test_system.name}'s date of birth, "
                f"{audit.format_date(db, company_id, born)}."
            )


def _refuse_short_chip(chip_id: str | None) -> None:
    """Checked when a chip ID is set or changed, so an animal carrying an
    older short one can still be edited for anything else."""
    if chip_id and len(chip_id.strip()) < MIN_CHIP_ID_LENGTH:
        _invalid(f"A chip ID is at least {MIN_CHIP_ID_LENGTH} characters.")


def _refuse_taken_identity(
    db: Session,
    *,
    company_id: UUID,
    name: str | None = None,
    species_id: UUID | None = None,
    chip_id: str | None = None,
    exclude_id: UUID | None = None,
) -> None:
    """An ID number belongs to one animal of its species, and a chip ID to
    one animal, whatever the case or stray spaces. "ts00001" beside "TS00001"
    was accepted, and two animals could share a chip, which leaves the weight
    import unable to tell which animal a row means (QA, 2026-10-12). Two
    species may share an ID number: the colony numbers each on its own
    (hamster 1001, rabbit 1001; Nii, 2026-11-12). The message names the
    animal that has it.
    """
    for value, column, message, scope in (
        (
            name,
            func.lower(TestSystem.name),
            "There is already a test system with the ID number {}.",
            (TestSystem.species_id == species_id,),
        ),
        (
            chip_id,
            func.lower(func.trim(TestSystem.chip_id)),
            "This Chip ID is already assigned to {}.",
            (),
        ),
    ):
        if not value or not value.strip():
            continue
        query = db.query(TestSystem.name).filter(
            TestSystem.company_id == company_id,
            column == value.strip().lower(),
            *scope,
        )
        if exclude_id is not None:
            query = query.filter(TestSystem.id != exclude_id)
        taken = query.first()
        if taken is not None:
            _conflict(message.format(taken[0]))


def _refuse_duplicate_name(
    db: Session,
    model,
    name: str | None,
    *,
    company_id: UUID,
    message: str,
    exclude_id: UUID | None = None,
    **scope,
) -> None:
    """Refuse, by name, what the table's unique constraint would refuse.

    Left to the database, a second M2519 or a second "Cage 143-1" came back as
    "A conflicting record already exists.", which says neither which field
    clashed nor with what (Nii's how-to dry run, 2026-10-12).
    """
    if not name:
        return
    query = db.query(model.id).filter(
        model.company_id == company_id, model.name == name
    )
    for column, value in scope.items():
        query = query.filter(getattr(model, column) == value)
    if exclude_id is not None:
        query = query.filter(model.id != exclude_id)
    if query.first() is not None:
        _conflict(message)


# Which animal this record IS. Everything else about a test system is a running
# record anyone with `update` may correct; these seven say which animal the
# running record belongs to, and a study report citing TS00042 has to keep
# meaning the same beagle a year later.
#
# Odoo locked `date_of_death`, `is_protien_dosed` and `is_surgery_attempted`
# alongside these. They are deliberately NOT locked here: recording a death is
# routine work a vet does on a Friday evening, and the two dosing flags are
# observations about what happened to the animal rather than statements about
# which animal it is. `chip_id` is unlocked in Odoo too — a chip gets re-read
# and corrected — and stays unlocked.
#
# The PO number is NOT one of them: it is paperwork about the animal, and the
# technician who mistypes one has to be able to put it right (Nii, 2026-11-18).
IDENTITY_FIELDS = frozenset(
    {
        "name",
        "species_id",
        "strain_id",
        "sex",
        "date_of_birth",
        "date_of_arrival",
        "vendor_id",
    }
)

_IDENTITY_LABELS = {
    "name": "ID number",
    "species_id": "species",
    "strain_id": "strain",
    "sex": "sex",
    "date_of_birth": "date of birth",
    "date_of_arrival": "date of arrival",
    "vendor_id": "supplier",
}


def holds_permission(db: Session, user_id: UUID | None, perm: str) -> bool:
    """Non-raising probe, for the gates that depend on WHICH fields were sent
    rather than which route was called. Same shape as products' cost probe:
    ``is_admin`` bypasses, otherwise the union of the user's groups for this
    app must contain the verb."""
    if user_id is None:
        return False
    user = db.query(User).filter(User.id == user_id).first()
    if user is None:
        return False
    if user.is_admin:
        return True
    return any(
        g.app_name == "test_management" and perm in set(g.permissions.split(","))
        for g in user.groups
    )


# ── Reference resolution ─────────────────────────────────────────────────────
# Each of these answers 404 for "not yours", never 403. A 403 would confirm the
# row exists, which is enough to enumerate another tenant's species list by id.


def _resolve_species(db: Session, species_id: UUID, *, company_id: UUID) -> Species:
    species = (
        db.query(Species)
        .filter(Species.id == species_id, Species.company_id == company_id)
        .first()
    )
    if species is None:
        _not_found("Species")
    return species


def _resolve_strain(
    db: Session, strain_id: UUID, *, company_id: UUID, species_id: UUID | None = None
) -> Strain:
    strain = (
        db.query(Strain)
        .filter(Strain.id == strain_id, Strain.company_id == company_id)
        .first()
    )
    if strain is None:
        _not_found("Strain")
    # A Beagle is not a strain of rat. Silently keeping a mismatched pair would
    # put a wrong strain name on every screen the animal appears on.
    if species_id is not None and strain.species_id != species_id:
        _invalid("That strain belongs to a different species.")
    return strain


def _resolve_partner(db: Session, partner_id: UUID, *, company_id: UUID) -> Partner:
    partner = (
        db.query(Partner)
        .filter(Partner.id == partner_id, Partner.company_id == company_id)
        .first()
    )
    if partner is None:
        _not_found("Partner")
    return partner


def _resolve_study(db: Session, study_id: UUID, *, company_id: UUID) -> RadarStudy:
    study = (
        db.query(RadarStudy)
        .filter(RadarStudy.id == study_id, RadarStudy.company_id == company_id)
        .first()
    )
    if study is None:
        _not_found("Study")
    return study


def _resolve_substance(
    db: Session, substance_id: UUID, *, company_id: UUID
) -> Substance:
    substance = (
        db.query(Substance)
        .filter(Substance.id == substance_id, Substance.company_id == company_id)
        .first()
    )
    if substance is None:
        _not_found("Substance")
    return substance


def _study_ref(study: RadarStudy | None) -> NamedRef | None:
    if study is None:
        return None
    name = (
        f"{study.study_number} · {study.title}" if study.study_number else study.title
    )
    return NamedRef(id=study.id, name=name)


def _substance_ref(substance: Substance | None) -> NamedRef | None:
    if substance is None:
        return None
    name = (
        f"{substance.number} · {substance.name}" if substance.name else substance.number
    )
    return NamedRef(id=substance.id, name=name)


# Substance Tracker's four registers onto this module's three kinds. Odoo had
# the same three catalogues (test_substance, controlled_substance,
# veterinary_medicine); a reagent is dosed as a test article would be.
_SUBSTANCE_KIND_TO_TYPE = {
    SubstanceKind.controlled: SubstanceType.controlled,
    SubstanceKind.veterinary: SubstanceType.veterinary,
    SubstanceKind.test_article: SubstanceType.test_article,
    SubstanceKind.reagent: SubstanceType.test_article,
}


def _study_by_number(db: Session, number: str | None, *, company_id: UUID):
    """The Study Radar study this name means, if exactly one does.

    The Study Record form has a single study field, "Name of the Study Date",
    typed or picked from the suggestions (Nii, 2026-10-09). A study is matched
    by its number first, then — for one not numbered yet, which Study Radar
    does only once it is won — by its title. A name that matches nothing, or
    more than one study, stays plain text (a routine check, an older study).
    """
    if not number or not number.strip():
        return None
    name = number.strip().lower()
    for column in (RadarStudy.study_number, RadarStudy.title):
        matches = (
            db.query(RadarStudy)
            .filter(RadarStudy.company_id == company_id, func.lower(column) == name)
            .limit(2)
            .all()
        )
        if len(matches) == 1:
            return matches[0]
        if matches:
            return None
    return None


def _fill_from_links(db: Session, values: dict, *, company_id: UUID) -> None:
    """Resolve a picked study or substance (404 across tenants) and fill what
    the pick implies but the form left blank: the study number and sponsor
    from the study, the substance's name and kind from the article."""
    if values.get("study_reference_id") is not None:
        study = _resolve_study(db, values["study_reference_id"], company_id=company_id)
        if not values.get("study_number"):
            values["study_number"] = study.study_number or study.title
        if values.get("sponsor_id") is None and study.sponsor_id is not None:
            values["sponsor_id"] = study.sponsor_id
    if values.get("substance_id") is not None:
        substance = _resolve_substance(
            db, values["substance_id"], company_id=company_id
        )
        if not values.get("substance_name"):
            values["substance_name"] = substance.name or substance.number
        if values.get("substance_type") is None:
            values["substance_type"] = _SUBSTANCE_KIND_TO_TYPE.get(substance.kind)


def list_client_options(db: Session, *, company_id: UUID) -> list[NamedRef]:
    """Active contacts, by name, for the Client picker on a study record.

    Served under this module's read right, as the study picker beside it is:
    the form read the Contacts app's own list, which needs a Contacts role, so
    a technician without one got a 403 and an empty Client picker (Nii's
    how-to dry run, 2026-10-12). Only the id and name; the contact itself
    stays the Contacts app's.
    """
    rows = (
        db.query(Partner.id, Partner.name)
        .filter(Partner.company_id == company_id, Partner.is_active.is_(True))
        .order_by(Partner.name)
        .all()
    )
    return [NamedRef(id=row.id, name=row.name) for row in rows]


def list_study_options(
    db: Session, *, company_id: UUID, q: str | None = None
) -> list[StudyOption]:
    """Active Study Radar studies, newest number first, for the picker."""
    query = db.query(RadarStudy).filter(
        RadarStudy.company_id == company_id, RadarStudy.is_active.is_(True)
    )
    if q:
        needle = f"%{q.strip()}%"
        query = query.filter(
            or_(RadarStudy.study_number.ilike(needle), RadarStudy.title.ilike(needle))
        )
    rows = (
        query.order_by(RadarStudy.study_number.desc().nulls_last(), RadarStudy.title)
        .limit(200)
        .all()
    )
    return [
        StudyOption(
            id=row.id,
            study_number=row.study_number,
            title=row.title,
            label=_study_ref(row).name,
        )
        for row in rows
    ]


def list_substance_options(
    db: Session, *, company_id: UUID, q: str | None = None
) -> list[SubstanceOption]:
    """Active articles in Substance Tracker's register, by number."""
    query = db.query(Substance).filter(
        Substance.company_id == company_id, Substance.is_active.is_(True)
    )
    if q:
        needle = f"%{q.strip()}%"
        query = query.filter(
            or_(Substance.number.ilike(needle), Substance.name.ilike(needle))
        )
    rows = query.order_by(Substance.number).limit(200).all()
    return [
        SubstanceOption(
            id=row.id,
            number=row.number,
            name=row.name,
            kind=row.kind.value,
            label=_substance_ref(row).name,
        )
        for row in rows
    ]


# ── Products that are live animals ───────────────────────────────────────────
#
# The flag and its species live on the product template (NAP-212); this module
# reads them so the tab lists only the flagged products instead of loading the
# whole catalogue, and finds one by name to add. Writes stay with the products
# API, which owns the template.


def _product_option(row: ProductTemplate) -> ProductOption:
    return ProductOption(
        id=row.id,
        name=row.name,
        # The code lives on the variant, not the template; the tab shows the name.
        default_code=None,
        is_test_system=bool(row.is_test_system),
        species_id=row.species_id,
        species=_named(row.species) if row.species_id else None,
        sex=row.sex.value if row.sex else None,
    )


def list_test_system_products(db: Session, *, company_id: UUID) -> list[ProductOption]:
    rows = (
        db.query(ProductTemplate)
        .filter(
            ProductTemplate.company_id == company_id,
            ProductTemplate.is_test_system.is_(True),
            ProductTemplate.active.is_(True),
        )
        .order_by(ProductTemplate.name)
        .all()
    )
    return [_product_option(r) for r in rows]


def update_test_system_product(
    db: Session, product_id: UUID, data: TestSystemProductUpdate, *, company_id: UUID
) -> ProductOption:
    """Flag a catalogue product as a live animal, or set the species and sex a
    receipt of it creates.

    Through this module and under `configure`, like the tab's list and search:
    the tab is a Test System Super User's screen, and saving it through the
    Products app's own update needed a Products role as well, so a Manager
    without one was shown the tab and refused every change (Nii's how-to dry
    run, 2026-10-12). Only the three test-system columns are written; the rest
    of the product stays the Products app's.
    """
    product = (
        db.query(ProductTemplate)
        .filter(
            ProductTemplate.id == product_id,
            ProductTemplate.company_id == company_id,
        )
        .first()
    )
    if product is None:
        _not_found("Product")
    provided = data.model_dump(exclude_unset=True)
    if provided.get("species_id") is not None:
        _resolve_species(db, provided["species_id"], company_id=company_id)
    for field, value in provided.items():
        setattr(product, field, value)
    if provided.get("is_test_system") is False:
        # Off the list, the species and sex mean nothing; left set, they would
        # come back with the flag as if somebody had just chosen them.
        product.species_id = None
        product.sex = None
    safe_commit(db)
    db.refresh(product)
    return _product_option(product)


def search_product_options(
    db: Session, *, company_id: UUID, q: str, limit: int = 20
) -> list[ProductOption]:
    """Active products whose name contains `q`; flagged ones included, marked,
    so the tab can say "already listed" rather than hide them."""
    needle = f"%{q.strip()}%"
    rows = (
        db.query(ProductTemplate)
        .filter(
            ProductTemplate.company_id == company_id,
            ProductTemplate.active.is_(True),
            ProductTemplate.name.ilike(needle),
        )
        .order_by(ProductTemplate.name)
        .limit(limit)
        .all()
    )
    return [_product_option(r) for r in rows]


def _resolve_user(db: Session, user_id: UUID, *, company_id: UUID) -> User:
    user = (
        db.query(User).filter(User.id == user_id, User.company_id == company_id).first()
    )
    if user is None:
        _not_found("User")
    return user


def _resolve_colony_status(
    db: Session, status_id: UUID, *, company_id: UUID
) -> ColonyStatus:
    row = (
        db.query(ColonyStatus)
        .filter(ColonyStatus.id == status_id, ColonyStatus.company_id == company_id)
        .first()
    )
    if row is None:
        _not_found("Status")
    return row


def _resolve_location(db: Session, location_id: UUID, *, company_id: UUID) -> Location:
    row = (
        db.query(Location)
        .filter(Location.id == location_id, Location.company_id == company_id)
        .first()
    )
    if row is None:
        _not_found("Location")
    return row


def _resolve_exam_part(db: Session, part_id: UUID, *, company_id: UUID) -> ExamPart:
    part = (
        db.query(ExamPart)
        .filter(ExamPart.id == part_id, ExamPart.company_id == company_id)
        .first()
    )
    if part is None:
        _not_found("Exam part")
    return part


def get_test_system(
    db: Session, test_system_id: UUID, *, company_id: UUID
) -> TestSystem:
    """The one lookup every child-record service calls first. A child row can
    only ever be attached to an animal the caller can already see, which is
    what keeps `company_id` consistent down the whole tree."""
    test_system = (
        db.query(TestSystem)
        .filter(
            TestSystem.id == test_system_id,
            TestSystem.company_id == company_id,
        )
        .first()
    )
    if test_system is None:
        _not_found("Test system")
    return test_system


def _user_ref(user: User | None) -> NamedRef | None:
    """A person by the name on their profile, else their email.

    The name is the profile's: `User` has no `full_name` of its own, so
    reading one off the user put every Performed By, Examined By and Reviewed
    By in the module, and in its reports, as an email address (Nii's how-to
    dry run, 2026-10-12).
    """
    if user is None:
        return None
    profile = getattr(user, "profile", None)
    name = ((profile.full_name if profile else None) or user.email or "").strip()
    return NamedRef(id=user.id, name=name or user.email)


def _named(obj) -> NamedRef | None:
    if obj is None:
        return None
    return NamedRef(id=obj.id, name=obj.name)


# ── Species policies ─────────────────────────────────────────────────────────


def list_species_policies(
    db: Session, *, company_id: UUID
) -> list[SpeciesPolicyResponse]:
    rows = (
        db.query(SpeciesPolicy)
        .filter(SpeciesPolicy.company_id == company_id)
        .order_by(SpeciesPolicy.created_at)
        .all()
    )
    return [_policy_response(row) for row in rows]


def _policy_response(row: SpeciesPolicy) -> SpeciesPolicyResponse:
    return SpeciesPolicyResponse(
        id=row.id,
        species_id=row.species_id,
        species=_named(row.species),
        rest_days_after_study=row.rest_days_after_study,
        rest_days_after_routine_check=row.rest_days_after_routine_check,
        physical_interval_months=row.physical_interval_months,
        applicable_vaccines=row.applicable_vaccines,
        not_applicable_record_types=list(row.not_applicable_record_types or []),
        display_name=row.display_name,
        weight_unit=row.weight_unit,
    )


def delete_species(db: Session, species_id: UUID, *, company_id: UUID) -> None:
    """Delete an unused species, its policy with it.

    The species list is HR's, shared with training and facility, so the
    species goes through HR's own delete; the route also needs HR's right to
    delete one. Refused, naming the use, while this module uses it: animals,
    strains, or products marked as live animals of it. HR's delete refuses
    while training or facility records use it; that refusal is put in words,
    and the policy, deleted in the same transaction, stays (QA, 2026-10-12:
    species could be added but never removed).
    """
    from api.v1.hr import services as hr_services

    species = _resolve_species(db, species_id, company_id=company_id)
    name = species.name
    uses = []
    for count, one, many in (
        (
            db.query(func.count(TestSystem.id))
            .filter(
                TestSystem.company_id == company_id, TestSystem.species_id == species_id
            )
            .scalar(),
            "test system",
            "test systems",
        ),
        (
            db.query(func.count(Strain.id))
            .filter(Strain.company_id == company_id, Strain.species_id == species_id)
            .scalar(),
            "strain",
            "strains",
        ),
        (
            db.query(func.count(ProductTemplate.id))
            .filter(
                ProductTemplate.company_id == company_id,
                ProductTemplate.species_id == species_id,
            )
            .scalar(),
            "test system product",
            "test system products",
        ),
    ):
        if count:
            uses.append(f"{count} {one if count == 1 else many}")
    if uses:
        listed = (
            uses[0] if len(uses) == 1 else ", ".join(uses[:-1]) + " and " + uses[-1]
        )
        _conflict(f"{name} is used by {listed}, so it cannot be deleted.")

    db.query(SpeciesPolicy).filter(
        SpeciesPolicy.company_id == company_id, SpeciesPolicy.species_id == species_id
    ).delete(synchronize_session=False)
    try:
        hr_services.delete_species(db, species_id, company_id=company_id)
    except HTTPException as exc:
        db.rollback()
        if exc.status_code == status.HTTP_409_CONFLICT:
            _conflict(
                f"{name} is used elsewhere in {config.APP_NAME} (training or facility records), "
                "so it cannot be deleted."
            )
        raise


def upsert_species_policy(
    db: Session, data: SpeciesPolicyUpsert, *, company_id: UUID
) -> SpeciesPolicyResponse:
    """One policy per species — writing again edits the existing row.

    Fields the caller did not send are left alone; fields sent as null are
    cleared back to "unanswered". That distinction is the whole reason the
    columns are nullable, so `exclude_unset` has to be what drives the write.
    """
    _resolve_species(db, data.species_id, company_id=company_id)

    policy = (
        db.query(SpeciesPolicy)
        .filter(
            SpeciesPolicy.company_id == company_id,
            SpeciesPolicy.species_id == data.species_id,
        )
        .first()
    )
    provided = data.model_dump(exclude_unset=True, exclude={"species_id"})

    if provided.get("weight_unit", ...) is None and "weight_unit" in provided:
        provided["weight_unit"] = WeightUnit.kilograms
    # A policy that says nothing is refused, so "Set up" stays "Set up" until
    # a rule is entered (QA, 2026-10-12: an empty Save turned it into "Edit").
    after = {
        field: provided.get(field, getattr(policy, field, None) if policy else None)
        for field in (
            "display_name",
            "rest_days_after_study",
            "rest_days_after_routine_check",
            "physical_interval_months",
            "applicable_vaccines",
            "not_applicable_record_types",
            "weight_unit",
        )
    }
    # An empty list of record types says nothing: every type applies.
    says_something = any(
        value not in (None, [])
        if field == "not_applicable_record_types"
        else value is not None
        for field, value in after.items()
        if field != "weight_unit"
    ) or after["weight_unit"] not in (None, WeightUnit.kilograms)
    if not says_something:
        _invalid("Enter at least one value. A species with no rules needs no policy.")

    if policy is None:
        policy = SpeciesPolicy(company_id=company_id, species_id=data.species_id)
        db.add(policy)
    for field, value in provided.items():
        # Enum members go in as their stored strings — the column is a plain
        # text array, so a VaccineType would round-trip as "VaccineType.rabies".
        if field == "applicable_vaccines" and value is not None:
            value = [v.value if hasattr(v, "value") else str(v) for v in value]
        setattr(policy, field, value)

    safe_commit(db)
    db.refresh(policy)
    return _policy_response(policy)


def delete_species_policy(db: Session, policy_id: UUID, *, company_id: UUID) -> None:
    policy = (
        db.query(SpeciesPolicy)
        .filter(SpeciesPolicy.id == policy_id, SpeciesPolicy.company_id == company_id)
        .first()
    )
    if policy is None:
        _not_found("Species policy")
    db.delete(policy)
    safe_commit(db)


# ── Strains ──────────────────────────────────────────────────────────────────


def list_strains(
    db: Session,
    *,
    company_id: UUID,
    species_id: UUID | None = None,
    include_inactive: bool = False,
) -> list[StrainResponse]:
    query = db.query(Strain).filter(Strain.company_id == company_id)
    if species_id is not None:
        query = query.filter(Strain.species_id == species_id)
    if not include_inactive:
        query = query.filter(Strain.is_active.is_(True))
    rows = query.order_by(Strain.name).all()
    return [
        StrainResponse(
            id=r.id,
            species_id=r.species_id,
            species=_named(r.species),
            name=r.name,
            is_active=r.is_active,
        )
        for r in rows
    ]


def create_strain(
    db: Session, data: StrainCreate, *, company_id: UUID
) -> StrainResponse:
    _resolve_species(db, data.species_id, company_id=company_id)
    _refuse_duplicate_name(
        db,
        Strain,
        data.name,
        company_id=company_id,
        species_id=data.species_id,
        message=f"That species already has a strain named {data.name}.",
    )
    strain = Strain(
        company_id=company_id,
        species_id=data.species_id,
        name=data.name,
        is_active=data.is_active,
    )
    db.add(strain)
    safe_commit(db)
    db.refresh(strain)
    return StrainResponse(
        id=strain.id,
        species_id=strain.species_id,
        species=_named(strain.species),
        name=strain.name,
        is_active=strain.is_active,
    )


def update_strain(
    db: Session, strain_id: UUID, data: StrainUpdate, *, company_id: UUID
) -> StrainResponse:
    strain = _resolve_strain(db, strain_id, company_id=company_id)
    provided = data.model_dump(exclude_unset=True)
    if "species_id" in provided and provided["species_id"] is None:
        _invalid("A strain needs a species.")
    moving = (
        provided.get("species_id") is not None
        and provided["species_id"] != strain.species_id
    )
    if moving:
        _resolve_species(db, provided["species_id"], company_id=company_id)
        # Moving a strain under another species while an animal carries it
        # would leave that animal's species and its strain's disagreeing — the
        # very mismatch _resolve_strain refuses on the way in. So a wrong
        # species can be corrected only until the strain is used (the rule
        # delete follows); after that the fix is a new strain.
        in_use = (
            db.query(TestSystem.id)
            .filter(
                TestSystem.company_id == company_id,
                TestSystem.strain_id == strain.id,
            )
            .first()
        )
        if in_use is not None:
            _conflict(
                "That strain is in use by one or more test systems, "
                "so its species cannot be changed."
            )
    # The name is unique within a species, so a move checks the name it keeps
    # against the species it moves to.
    target_species = provided["species_id"] if moving else strain.species_id
    name_to_check = provided.get("name") or (strain.name if moving else None)
    _refuse_duplicate_name(
        db,
        Strain,
        name_to_check,
        company_id=company_id,
        species_id=target_species,
        exclude_id=strain.id,
        message=f"That species already has a strain named {name_to_check}.",
    )
    for field, value in provided.items():
        setattr(strain, field, value)
    safe_commit(db)
    db.refresh(strain)
    return StrainResponse(
        id=strain.id,
        species_id=strain.species_id,
        species=_named(strain.species),
        name=strain.name,
        is_active=strain.is_active,
    )


def delete_strain(db: Session, strain_id: UUID, *, company_id: UUID) -> None:
    strain = _resolve_strain(db, strain_id, company_id=company_id)
    in_use = (
        db.query(TestSystem.id)
        .filter(TestSystem.company_id == company_id, TestSystem.strain_id == strain_id)
        .first()
    )
    if in_use is not None:
        # The FK is SET NULL, so the delete would succeed and quietly blank the
        # strain on every animal carrying it. Refusing says what happened.
        _conflict(
            "That strain is in use by one or more test systems, so it cannot be deleted."
        )
    db.delete(strain)
    safe_commit(db)


# ── Exam parts ───────────────────────────────────────────────────────────────


def list_exam_parts(
    db: Session, *, company_id: UUID, include_inactive: bool = False
) -> list[ExamPartResponse]:
    query = db.query(ExamPart).filter(ExamPart.company_id == company_id)
    if not include_inactive:
        query = query.filter(ExamPart.is_active.is_(True))
    rows = query.order_by(ExamPart.sequence, ExamPart.name).all()
    return [ExamPartResponse.model_validate(r) for r in rows]


def create_exam_part(
    db: Session, data: ExamPartCreate, *, company_id: UUID
) -> ExamPartResponse:
    part = ExamPart(
        company_id=company_id,
        name=data.name,
        sequence=data.sequence,
        is_active=data.is_active,
    )
    db.add(part)
    safe_commit(db)
    db.refresh(part)
    return ExamPartResponse.model_validate(part)


def update_exam_part(
    db: Session, part_id: UUID, data: ExamPartUpdate, *, company_id: UUID
) -> ExamPartResponse:
    part = _resolve_exam_part(db, part_id, company_id=company_id)
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(part, field, value)
    safe_commit(db)
    db.refresh(part)
    return ExamPartResponse.model_validate(part)


def delete_exam_part(db: Session, part_id: UUID, *, company_id: UUID) -> None:
    """Refused outright once findings reference it — the FK is RESTRICT, and a
    raw IntegrityError reads as "a conflicting record already exists", which
    tells the reader nothing about which record or why."""
    from .models import PhysicalExamFinding

    part = _resolve_exam_part(db, part_id, company_id=company_id)
    in_use = (
        db.query(PhysicalExamFinding.id)
        .filter(PhysicalExamFinding.part_id == part_id)
        .first()
    )
    if in_use is not None:
        _conflict(
            "That body part appears in recorded exam findings, so it cannot be deleted."
        )
    db.delete(part)
    safe_commit(db)


# ── Test systems ─────────────────────────────────────────────────────────────


def _next_test_system_name(db: Session, *, company_id: UUID) -> str:
    draw = sequences_services.next_by_code(db, company_id, "tsys")
    if draw is None:
        _invalid(
            "No sequence configured for test system numbering. "
            "Add a `tsys` sequence in Settings."
        )
    return draw.formatted


def _check_arrival(
    db: Session, arrival: date | None, *, born: date | None, company_id: UUID
) -> None:
    """An arrival has happened, and not before the animal was born."""
    check_not_future(
        arrival,
        today=company_today(db, company_id),
        label="Date of arrival",
        field="date_of_arrival",
    )
    try:
        check_date_order(
            born,
            arrival,
            start_label="Date of birth",
            end_label="Date of arrival",
            end_field="date_of_arrival",
        )
    except FieldValueError as exc:
        raise field_error("date_of_arrival", str(exc)) from exc


# "PO", then an optional ":", "#" or "-", then the order number: an optional
# "AS" and two or three groups of digits joined by hyphens. The same pattern
# migration c5e7a9b1d3f6 runs in SQL; `test_po_number_from_notes.py` holds the
# two to the same answers.
_PO_IN_NOTES = re.compile(
    r"\bP\.?O\b\s*[:#-]?\s*((?:AS\s*)?[0-9]{2,4}(?:-[0-9]{2,5}){1,2})", re.IGNORECASE
)


def po_number_from_notes(notes: str | None) -> str | None:
    """The purchase order staff wrote in Additional Notes before the animal
    had a PO number field: "PO AS2508-2388", "PO: AS2510-2569", "PO 0527-2026".
    "AS 2508-2388" reads as "AS2508-2388", as the orders are numbered."""
    found = _PO_IN_NOTES.search(notes or "")
    if found is None:
        return None
    return re.sub(r"^AS\s+", "AS", found.group(1).upper())


def create_test_system(
    db: Session, data: TestSystemCreate, *, company_id: UUID
) -> TestSystemResponse:
    _resolve_species(db, data.species_id, company_id=company_id)
    if data.strain_id is not None:
        _resolve_strain(
            db, data.strain_id, company_id=company_id, species_id=data.species_id
        )
    if data.vendor_id is not None:
        _resolve_partner(db, data.vendor_id, company_id=company_id)
    if data.status_id is not None:
        _resolve_colony_status(db, data.status_id, company_id=company_id)
    if data.location_id is not None:
        _resolve_location(db, data.location_id, company_id=company_id)

    if (
        data.date_of_birth is not None
        and data.date_of_death is not None
        and data.date_of_death < data.date_of_birth
    ):
        _invalid("The date of death is before the date of birth.")
    _check_arrival(
        db, data.date_of_arrival, born=data.date_of_birth, company_id=company_id
    )
    name = data.name or _next_test_system_name(db, company_id=company_id)
    _refuse_short_chip(data.chip_id)
    _refuse_taken_identity(
        db,
        company_id=company_id,
        name=name,
        species_id=data.species_id,
        chip_id=data.chip_id,
    )

    test_system = TestSystem(
        company_id=company_id,
        name=name,
        **data.model_dump(exclude={"name"}),
    )
    db.add(test_system)
    safe_commit(db)
    db.refresh(test_system)
    return build_test_system_response(db, test_system, company_id=company_id)


# The animal's own fields its thread notes a change to (`update_test_system`).
_NOTED_FIELDS = {
    "name",
    "species_id",
    "strain_id",
    "sex",
    "date_of_birth",
    "status_id",
    "location_id",
    "date_of_death",
    "is_active",
    "date_of_arrival",
    "vendor_id",
    "po_number",
}


def update_test_system(
    db: Session,
    test_system_id: UUID,
    data: TestSystemUpdate,
    *,
    company_id: UUID,
    can_amend_identity: bool = True,
    can_archive: bool = True,
    actor_id: UUID | None = None,
) -> TestSystemResponse:
    test_system = get_test_system(db, test_system_id, company_id=company_id)
    provided = data.model_dump(exclude_unset=True)
    # What the animal's thread records about the change: which animal it is,
    # where it is kept and what for, and whether it is alive and on the lists.
    before = {
        key: value
        for key, value in audit.snapshot(test_system).items()
        if key in _NOTED_FIELDS
    }

    # Archiving takes the animal off every list and board. Checked against a
    # CHANGE, like the identity fields, so a form that re-sends is_active as it
    # already is isn't refused.
    if (
        not can_archive
        and "is_active" in provided
        and provided["is_active"] != test_system.is_active
    ):
        _forbidden("Archiving or restoring a test system needs the 'archive' right.")

    # Two narrowings, both deliberate.
    #
    # Checked against the fields that would actually CHANGE, not the fields
    # sent, so a form that PATCHes the whole record every time is not refused
    # for re-sending the species it already had.
    #
    # And filling a BLANK is never an amendment. The rule is that identity must
    # not drift; setting something nobody had set yet is not drift, it is the
    # arrival paperwork. Animals created from a purchase order line arrive with
    # no date of birth and no strain, and locking those behind Admin would mean
    # the person unpacking the crate cannot record what is in it. (Odoo locked
    # on create regardless, which is why its own intake button produced animals
    # with blank ID numbers that only a super user could fix.)
    if not can_amend_identity:
        changing = sorted(
            _IDENTITY_LABELS[field]
            for field in IDENTITY_FIELDS & provided.keys()
            if getattr(test_system, field) is not None
            and provided[field] != getattr(test_system, field)
        )
        if changing:
            _forbidden(
                "Changing a test system's "
                + ", ".join(changing)
                + " needs the 'amend identity' right. Everything else on this "
                "record can be edited without it."
            )

    # Species may move; the strain has to still make sense afterwards, whether
    # the caller changed one, the other, or both in the same request.
    new_species_id = provided.get("species_id", test_system.species_id)
    if "species_id" in provided and provided["species_id"] is not None:
        _resolve_species(db, provided["species_id"], company_id=company_id)

    new_strain_id = provided.get("strain_id", test_system.strain_id)
    if new_strain_id is not None:
        _resolve_strain(
            db, new_strain_id, company_id=company_id, species_id=new_species_id
        )

    if provided.get("vendor_id") is not None:
        _resolve_partner(db, provided["vendor_id"], company_id=company_id)
    if provided.get("status_id") is not None:
        _resolve_colony_status(db, provided["status_id"], company_id=company_id)
    if provided.get("location_id") is not None:
        _resolve_location(db, provided["location_id"], company_id=company_id)
    if provided.get("chip_id") != test_system.chip_id:
        _refuse_short_chip(provided.get("chip_id"))
    _refuse_taken_identity(
        db,
        company_id=company_id,
        # The name is checked against the species the animal ends up in: a
        # change of species alone can also land on a taken ID number.
        name=provided.get("name", test_system.name),
        species_id=new_species_id,
        chip_id=provided.get("chip_id"),
        exclude_id=test_system.id,
    )

    born = provided.get("date_of_birth", test_system.date_of_birth)
    died = provided.get("date_of_death", test_system.date_of_death)
    if born is not None and died is not None and died < born:
        _invalid("The date of death is before the date of birth.")
    # Only when the arrival date itself is being set: imported animals hold
    # arrival dates the rule would refuse, and editing something else on one
    # of them must still save.
    arrival = provided.get("date_of_arrival")
    if arrival is not None and arrival != test_system.date_of_arrival:
        _check_arrival(db, arrival, born=born, company_id=company_id)

    for field, value in provided.items():
        setattr(test_system, field, value)

    safe_commit(db)
    db.refresh(test_system)
    audit.log_update(
        db,
        company_id=company_id,
        test_system_id=test_system.id,
        actor_id=actor_id,
        label=str(before.get("name") or test_system.name),
        before=before,
        row=test_system,
    )
    return build_test_system_response(db, test_system, company_id=company_id)


def delete_test_system(db: Session, test_system_id: UUID, *, company_id: UUID) -> None:
    """Hard delete, Admin only. Every child row goes with it (CASCADE).

    Ordinary use archives instead (`is_active = false`) — the weights and exam
    history of an animal that lived here are the colony's record, and a study
    report written next year still has to be able to cite them.
    """
    test_system = get_test_system(db, test_system_id, company_id=company_id)
    db.delete(test_system)
    safe_commit(db)


#: The list's sortable columns, as the keys the page sends. Each one is SQL:
#: the list is paged in the database, so the order has to be too. Until
#: 2026-11-10 the whole colony was loaded, every animal's weight, availability
#: and next due date worked out in Python, and the result sorted and then
#: paged — fine at a hundred animals, a three-second wait at the 8,031 the
#: Odoo import brought in (Nii). Blanks go last whichever way a column runs:
#: an animal nobody has weighed is not the lightest, and not the heaviest
#: either.
TEST_SYSTEM_SORT_KEYS = frozenset(
    {
        "name",
        "current_weight",
        "date_of_birth",
        "age",
        "location",
        "sex",
        "status",
        "species",
        "chip_id",
        "next_due",
        "date_of_death",
        "date_of_arrival",
        "po_number",
    }
)


def test_systems_query(
    db: Session,
    *,
    company_id: UUID,
    search: str | None = None,
    arrived_from: date | None = None,
    arrived_to: date | None = None,
    species_id: UUID | None = None,
    sex=None,
    include_archived: bool = False,
    archived_only: bool = False,
    alive_only: bool = False,
    available_only: bool = False,
    dead_only: bool = False,
    sort: str | None = None,
    due_within_days: int | None = None,
    on: date | None = None,
) -> Query:
    """The colony list, filtered and ordered in the database, ready to page.

    The derived columns — current weight, availability, next due — come from
    the subqueries in `derived` that `build_test_system_list` reads for the
    page it is then given, so each figure has one definition whether it is
    filtered on here or shown there. Each subquery is joined only when the
    request needs it: the Alive tab in ID order touches none of them.
    """
    reference = on or date.today()
    query = db.query(TestSystem).filter(TestSystem.company_id == company_id)

    if archived_only:
        query = query.filter(TestSystem.is_active.is_(False))
    elif not include_archived:
        query = query.filter(TestSystem.is_active.is_(True))
    if alive_only:
        query = query.filter(derived.alive_clause(reference))
    if dead_only:
        query = query.filter(derived.dead_clause(reference))
    if species_id is not None:
        query = query.filter(TestSystem.species_id == species_id)
    if sex is not None:
        query = query.filter(TestSystem.sex == sex)
    if search:
        query = query.filter(
            ilike_any(search, TestSystem.name, TestSystem.chip_id, TestSystem.po_number)
        )
    if arrived_from is not None:
        query = query.filter(TestSystem.date_of_arrival >= arrived_from)
    if arrived_to is not None:
        query = query.filter(TestSystem.date_of_arrival <= arrived_to)

    key, descending = parse_sort(sort)
    if key not in TEST_SYSTEM_SORT_KEYS:
        key = None

    if available_only:
        query, open_study, last_close = derived.join_study_state(query, company_id)
        query = query.filter(
            derived.available_clause(open_study, last_close, reference)
        )

    next_due_on = None
    if due_within_days is not None or key == "next_due":
        next_due = derived.next_due_subquery(company_id)
        query = query.outerjoin(next_due, next_due.c.test_system_id == TestSystem.id)
        # Dead animals have nothing due, whatever their records say.
        next_due_on = case(
            (derived.alive_clause(reference), next_due.c.next_due_on), else_=None
        )
    if due_within_days is not None:
        # Overdue included: "needs attention" is anything at or past its date,
        # not only what falls inside the window.
        horizon = reference + timedelta(days=due_within_days)
        query = query.filter(next_due_on <= horizon)

    if key == "current_weight":
        latest = derived.latest_weight_subquery(company_id)
        query = query.outerjoin(latest, latest.c.test_system_id == TestSystem.id)
        column = latest.c.grams
    elif key == "name":
        column = func.lower(TestSystem.name)
    elif key == "date_of_birth":
        column = TestSystem.date_of_birth
    elif key == "age":
        # Days old: the youngest first on the way up, as the page reads it.
        column = literal(reference, Date) - TestSystem.date_of_birth
    elif key == "location":
        query = query.outerjoin(Location, Location.id == TestSystem.location_id)
        column = func.lower(Location.name)
    elif key == "sex":
        # By the word, not the enum's declaration order: the page shows words.
        column = cast(TestSystem.sex, String)
    elif key == "status":
        query = query.outerjoin(ColonyStatus, ColonyStatus.id == TestSystem.status_id)
        column = func.lower(ColonyStatus.name)
    elif key == "species":
        # Under this module's name for the species when one is set, which is
        # the name the column shows.
        query = query.outerjoin(Species, Species.id == TestSystem.species_id)
        if not available_only:
            query = query.outerjoin(
                SpeciesPolicy,
                (SpeciesPolicy.company_id == TestSystem.company_id)
                & (SpeciesPolicy.species_id == TestSystem.species_id),
            )
        column = func.lower(func.coalesce(SpeciesPolicy.display_name, Species.name))
    elif key == "chip_id":
        column = func.lower(TestSystem.chip_id)
    elif key == "next_due":
        column = next_due_on
    elif key == "date_of_death":
        column = TestSystem.date_of_death
    elif key == "date_of_arrival":
        column = TestSystem.date_of_arrival
    elif key == "po_number":
        column = func.lower(TestSystem.po_number)
    elif due_within_days is not None:
        # Needs attention reads soonest first unless a heading says otherwise.
        column = next_due_on
    else:
        column = None

    # ID number, then the primary key, break every tie, so a page boundary
    # never splits or repeats an animal.
    if column is None:
        return query.order_by(TestSystem.name, TestSystem.id)
    direction = column.desc() if descending else column.asc()
    return query.order_by(direction.nulls_last(), TestSystem.name, TestSystem.id)


def list_test_systems(db: Session, **filters) -> list[TestSystemListItem]:
    """Every row of the list at once, for a caller that is not paging."""
    rows = test_systems_query(db, **filters).all()
    return build_test_system_list(
        db, rows, company_id=filters["company_id"], on=filters.get("on")
    )


def _species_display(db: Session, *, company_id: UUID) -> dict[UUID, SpeciesPolicy]:
    """Species policies by species, for the label and weight unit this module
    shows. One query per list, not one per row."""
    return {
        p.species_id: p
        for p in db.query(SpeciesPolicy).filter(SpeciesPolicy.company_id == company_id)
    }


def _species_ref(
    row: TestSystem, policies: dict[UUID, SpeciesPolicy]
) -> NamedRef | None:
    """HR's species, under this module's name for it when one is set."""
    ref = _named(row.species)
    policy = policies.get(row.species_id)
    if ref is not None and policy is not None and policy.display_name:
        return NamedRef(id=ref.id, name=policy.display_name)
    return ref


def _weight_unit(row: TestSystem, policies: dict[UUID, SpeciesPolicy]) -> WeightUnit:
    policy = policies.get(row.species_id)
    return (
        policy.weight_unit
        if policy is not None and policy.weight_unit
        else WeightUnit.kilograms
    )


def build_test_system_list(
    db: Session,
    rows: list[TestSystem],
    *,
    company_id: UUID,
    on: date | None = None,
) -> list[TestSystemListItem]:
    """One batched pass for the whole page — three queries regardless of how
    many animals are on it."""
    if not rows:
        return []

    ids = [r.id for r in rows]
    weights = derived.current_weights_for(
        db, company_id=company_id, test_system_ids=ids
    )
    weight_change = derived.weight_percent_change_for(
        db, company_id=company_id, test_system_ids=ids
    )
    availability = derived.availability_for(
        db, company_id=company_id, test_systems=rows, on=on
    )
    policies = _species_display(db, company_id=company_id)
    next_due = _next_due_for(db, company_id=company_id, rows=rows, on=on)

    items = []
    for row in rows:
        years, months = derived.age_of(row.date_of_birth, on=on)
        available, reason = availability.get(row.id, (False, None))
        due_on, due_label = next_due.get(row.id, (None, None))
        items.append(
            TestSystemListItem(
                id=row.id,
                name=row.name,
                species=_species_ref(row, policies),
                weight_unit=_weight_unit(row, policies),
                strain=_named(row.strain),
                sex=row.sex,
                date_of_birth=row.date_of_birth,
                date_of_arrival=row.date_of_arrival,
                date_of_death=row.date_of_death,
                chip_id=row.chip_id,
                po_number=row.po_number,
                is_active=row.is_active,
                status=_named(row.status),
                location=_named(row.location),
                age_years=years if row.date_of_birth else None,
                age_months=months if row.date_of_birth else None,
                current_weight_grams=weights.get(row.id),
                body_weight_percent_change=weight_change.get(row.id),
                is_alive=not derived.is_dead(row, on=on),
                is_available=available,
                unavailable_reason=reason,
                next_due_on=due_on,
                next_due_label=due_label,
            )
        )
    return items


def _next_due_for(
    db: Session, *, company_id: UUID, rows: list[TestSystem], on: date | None = None
) -> dict[UUID, tuple[date, str]]:
    """The soonest due date per animal and what it is for, from the same two
    batched passes the Due list uses. Dead animals have nothing due."""
    living = [r for r in rows if not derived.is_dead(r, on=on)]
    if not living:
        return {}
    ids = [r.id for r in living]
    soonest: dict[UUID, tuple[date, str]] = {}
    for ts_id, due in derived.next_vaccination_due_for(
        db, company_id=company_id, test_system_ids=ids
    ).items():
        soonest[ts_id] = (due, "Vaccination")
    for ts_id, (_last, due) in derived.physical_due_for(
        db, company_id=company_id, test_systems=living
    ).items():
        if due is not None and (ts_id not in soonest or due < soonest[ts_id][0]):
            soonest[ts_id] = (due, "Physical exam")
    return soonest


def build_test_system_response(
    db: Session, row: TestSystem, *, company_id: UUID, on: date | None = None
) -> TestSystemResponse:
    base = build_test_system_list(db, [row], company_id=company_id, on=on)[0]

    assignments = (
        db.query(StudyAssignment)
        .filter(
            StudyAssignment.company_id == company_id,
            StudyAssignment.test_system_id == row.id,
        )
        .all()
    )
    physicals = derived.physical_due_for(db, company_id=company_id, test_systems=[row])
    last_on, due_on = physicals.get(row.id, (None, None))
    vaccine_due = derived.next_vaccination_due_for(
        db, company_id=company_id, test_system_ids=[row.id]
    ).get(row.id)

    return TestSystemResponse(
        **base.model_dump(),
        vendor=_named(row.vendor),
        maternal_chip_id=row.maternal_chip_id,
        paternal_chip_id=row.paternal_chip_id,
        born_in_house=row.born_in_house,
        is_protein_dosed=row.is_protein_dosed,
        is_surgery_attempted=row.is_surgery_attempted,
        temperament=row.temperament,
        additional_notes=row.additional_notes,
        times_dosed=derived.times_dosed(assignments),
        times_bled=_count_blood_collections(db, company_id, row.id),
        highest_pain_category=derived.highest_pain_category(assignments),
        last_physical_on=last_on,
        physical_due_on=due_on,
        next_vaccination_due_on=vaccine_due,
    )


def _count_blood_collections(
    db: Session, company_id: UUID, test_system_id: UUID
) -> int:
    """Imported locally: `records` imports this module for its tenancy helpers,
    so a module-level import back would be a cycle."""
    from .records import count_blood_collections

    return count_blood_collections(
        db, company_id=company_id, test_system_id=test_system_id
    )


def read_test_system(
    db: Session, test_system_id: UUID, *, company_id: UUID
) -> TestSystemResponse:
    row = get_test_system(db, test_system_id, company_id=company_id)
    return build_test_system_response(db, row, company_id=company_id)


# ── Weights ──────────────────────────────────────────────────────────────────


def _weight_response(row: Weight, previous: Weight | None = None) -> WeightResponse:
    """`previous` is the weighing before this one by date. The change columns
    are worked out here, per list, rather than stored: they move every time an
    earlier weighing is corrected or a backdated one is added."""
    change = None
    percent = None
    if previous is not None and previous.grams:
        change = (row.grams - previous.grams).quantize(Decimal("0.01"))
        percent = ((row.grams - previous.grams) / previous.grams * 100).quantize(
            Decimal("0.01")
        )
    return WeightResponse(
        id=row.id,
        test_system_id=row.test_system_id,
        grams=row.grams,
        value_entered=derived.from_grams(row.grams, row.unit_entered),
        unit_entered=row.unit_entered,
        weighed_on=row.weighed_on,
        recorded_by=_user_ref(row.recorded_by),
        scale_reference=row.scale_reference,
        bcs_score=row.bcs_score,
        comment=row.comment,
        change_grams=change,
        change_percent=percent,
    )


def list_weights(
    db: Session, test_system_id: UUID, *, company_id: UUID
) -> list[WeightResponse]:
    get_test_system(db, test_system_id, company_id=company_id)
    rows = (
        db.query(Weight)
        .filter(
            Weight.company_id == company_id, Weight.test_system_id == test_system_id
        )
        .order_by(Weight.weighed_on.desc(), Weight.created_at.desc())
        .all()
    )
    # Newest first, so each row's "previous" is the one after it.
    return [
        _weight_response(r, rows[i + 1] if i + 1 < len(rows) else None)
        for i, r in enumerate(rows)
    ]


def create_weight(
    db: Session,
    test_system_id: UUID,
    data: WeightCreate,
    *,
    company_id: UUID,
    user_id: UUID | None = None,
) -> WeightResponse:
    test_system = get_test_system(db, test_system_id, company_id=company_id)
    check_not_before_birth(db, test_system, data.weighed_on, company_id=company_id)
    if data.recorded_by_id is not None:
        _resolve_user(db, data.recorded_by_id, company_id=company_id)
    weight = Weight(
        company_id=company_id,
        test_system_id=test_system_id,
        grams=derived.to_grams(data.value, data.unit),
        unit_entered=data.unit,
        weighed_on=data.weighed_on,
        bcs_score=data.bcs_score,
        recorded_by_id=data.recorded_by_id or user_id,
        scale_reference=data.scale_reference,
        comment=data.comment,
    )
    db.add(weight)
    safe_commit(db)
    db.refresh(weight)
    return _weight_response(weight)


def update_weight(
    db: Session,
    test_system_id: UUID,
    weight_id: UUID,
    data: WeightUpdate,
    *,
    company_id: UUID,
    actor_id: UUID | None = None,
) -> WeightResponse:
    get_test_system(db, test_system_id, company_id=company_id)
    weight = (
        db.query(Weight)
        .filter(
            Weight.id == weight_id,
            Weight.company_id == company_id,
            Weight.test_system_id == test_system_id,
        )
        .first()
    )
    if weight is None:
        _not_found("Weight")

    before = audit.snapshot(weight)
    provided = data.model_dump(exclude_unset=True)
    check_not_before_birth(
        db, weight.test_system, provided.get("weighed_on"), company_id=company_id
    )
    # Value and unit are two halves of one number. Changing either has to
    # reconvert from whichever pair the row ends up with, or a row switched
    # from kg to g would keep its kilogram-scaled grams.
    if "value" in provided or "unit" in provided:
        unit = provided.get("unit", weight.unit_entered)
        value = provided.get(
            "value", derived.from_grams(weight.grams, weight.unit_entered)
        )
        weight.grams = derived.to_grams(value, unit)
        weight.unit_entered = unit
    if provided.get("recorded_by_id") is not None:
        _resolve_user(db, provided["recorded_by_id"], company_id=company_id)
    for field in (
        "weighed_on",
        "scale_reference",
        "comment",
        "bcs_score",
        "recorded_by_id",
    ):
        if field in provided:
            setattr(weight, field, provided[field])

    safe_commit(db)
    db.refresh(weight)
    audit.log_update(
        db,
        company_id=company_id,
        test_system_id=test_system_id,
        actor_id=actor_id,
        label="Weight",
        before=before,
        row=weight,
    )
    return _weight_response(weight)


def delete_weight(
    db: Session,
    test_system_id: UUID,
    weight_id: UUID,
    *,
    company_id: UUID,
    actor_id: UUID | None = None,
) -> None:
    get_test_system(db, test_system_id, company_id=company_id)
    weight = (
        db.query(Weight)
        .filter(
            Weight.id == weight_id,
            Weight.company_id == company_id,
            Weight.test_system_id == test_system_id,
        )
        .first()
    )
    if weight is None:
        _not_found("Weight")
    before = audit.snapshot(weight)
    db.delete(weight)
    safe_commit(db)
    audit.log_delete(
        db,
        company_id=company_id,
        test_system_id=test_system_id,
        actor_id=actor_id,
        label="Weight",
        before=before,
    )


# ── Temperatures ─────────────────────────────────────────────────────────────


def _temperature_response(row: Temperature) -> TemperatureResponse:
    return TemperatureResponse(
        id=row.id,
        test_system_id=row.test_system_id,
        degrees_c=row.degrees_c,
        taken_on=row.taken_on,
        recorded_by=_user_ref(row.recorded_by),
        device_reference=row.device_reference,
        comment=row.comment,
    )


def list_temperatures(
    db: Session, test_system_id: UUID, *, company_id: UUID
) -> list[TemperatureResponse]:
    get_test_system(db, test_system_id, company_id=company_id)
    rows = (
        db.query(Temperature)
        .filter(
            Temperature.company_id == company_id,
            Temperature.test_system_id == test_system_id,
        )
        .order_by(Temperature.taken_on.desc(), Temperature.created_at.desc())
        .all()
    )
    return [_temperature_response(r) for r in rows]


def create_temperature(
    db: Session,
    test_system_id: UUID,
    data: TemperatureCreate,
    *,
    company_id: UUID,
    user_id: UUID | None = None,
) -> TemperatureResponse:
    test_system = get_test_system(db, test_system_id, company_id=company_id)
    check_not_before_birth(db, test_system, data.taken_on, company_id=company_id)
    if data.recorded_by_id is not None:
        _resolve_user(db, data.recorded_by_id, company_id=company_id)
    row = Temperature(
        company_id=company_id,
        test_system_id=test_system_id,
        degrees_c=data.degrees_c,
        taken_on=data.taken_on,
        recorded_by_id=data.recorded_by_id or user_id,
        device_reference=data.device_reference,
        comment=data.comment,
    )
    db.add(row)
    safe_commit(db)
    db.refresh(row)
    return _temperature_response(row)


def update_temperature(
    db: Session,
    test_system_id: UUID,
    temperature_id: UUID,
    data: TemperatureUpdate,
    *,
    company_id: UUID,
    actor_id: UUID | None = None,
) -> TemperatureResponse:
    get_test_system(db, test_system_id, company_id=company_id)
    row = (
        db.query(Temperature)
        .filter(
            Temperature.id == temperature_id,
            Temperature.company_id == company_id,
            Temperature.test_system_id == test_system_id,
        )
        .first()
    )
    if row is None:
        _not_found("Temperature")
    before = audit.snapshot(row)
    check_not_before_birth(
        db,
        row.test_system,
        data.model_dump(exclude_unset=True).get("taken_on"),
        company_id=company_id,
    )
    for field, value in data.model_dump(exclude_unset=True).items():
        setattr(row, field, value)
    safe_commit(db)
    db.refresh(row)
    audit.log_update(
        db,
        company_id=company_id,
        test_system_id=test_system_id,
        actor_id=actor_id,
        label="Body temperature",
        before=before,
        row=row,
    )
    return _temperature_response(row)


def delete_temperature(
    db: Session,
    test_system_id: UUID,
    temperature_id: UUID,
    *,
    company_id: UUID,
    actor_id: UUID | None = None,
) -> None:
    get_test_system(db, test_system_id, company_id=company_id)
    row = (
        db.query(Temperature)
        .filter(
            Temperature.id == temperature_id,
            Temperature.company_id == company_id,
            Temperature.test_system_id == test_system_id,
        )
        .first()
    )
    if row is None:
        _not_found("Temperature")
    before = audit.snapshot(row)
    db.delete(row)
    safe_commit(db)
    audit.log_delete(
        db,
        company_id=company_id,
        test_system_id=test_system_id,
        actor_id=actor_id,
        label="Body temperature",
        before=before,
    )


# ── Study assignments ────────────────────────────────────────────────────────


def _assignment_response(row: StudyAssignment) -> StudyAssignmentResponse:
    return StudyAssignmentResponse(
        id=row.id,
        test_system_id=row.test_system_id,
        study_number=row.study_number,
        study_date=row.study_date,
        study_reference_id=row.study_reference_id,
        study=_study_ref(row.study),
        sponsor=_named(row.sponsor),
        dose_route=row.dose_route,
        substance_type=row.substance_type,
        substance_id=row.substance_id,
        substance=_substance_ref(row.substance),
        substance_name=row.substance_name,
        initiated_on=row.initiated_on,
        closed_on=row.closed_on,
        pain_category=row.pain_category,
        is_routine_check=row.is_routine_check,
    )


def list_study_assignments(
    db: Session, test_system_id: UUID, *, company_id: UUID
) -> list[StudyAssignmentResponse]:
    get_test_system(db, test_system_id, company_id=company_id)
    rows = (
        db.query(StudyAssignment)
        .filter(
            StudyAssignment.company_id == company_id,
            StudyAssignment.test_system_id == test_system_id,
        )
        .order_by(
            StudyAssignment.initiated_on.desc(), StudyAssignment.created_at.desc()
        )
        .all()
    )
    return [_assignment_response(r) for r in rows]


def _check_assignment_dates(initiated_on, closed_on) -> None:
    if initiated_on is not None and closed_on is not None and closed_on < initiated_on:
        _invalid("A study cannot close before it starts.")


def create_study_assignment(
    db: Session,
    test_system_id: UUID,
    data: StudyAssignmentCreate,
    *,
    company_id: UUID,
) -> StudyAssignmentResponse:
    test_system = get_test_system(db, test_system_id, company_id=company_id)
    check_not_before_birth(
        db, test_system, data.initiated_on, data.closed_on, company_id=company_id
    )
    if data.sponsor_id is not None:
        _resolve_partner(db, data.sponsor_id, company_id=company_id)
    _check_assignment_dates(data.initiated_on, data.closed_on)

    values = data.model_dump()
    if values.get("study_reference_id") is None:
        study = _study_by_number(db, values.get("study_number"), company_id=company_id)
        if study is not None:
            values["study_reference_id"] = study.id
    _fill_from_links(db, values, company_id=company_id)
    row = StudyAssignment(
        company_id=company_id,
        test_system_id=test_system_id,
        **values,
    )
    db.add(row)
    safe_commit(db)
    db.refresh(row)
    return _assignment_response(row)


def update_study_assignment(
    db: Session,
    test_system_id: UUID,
    assignment_id: UUID,
    data: StudyAssignmentUpdate,
    *,
    company_id: UUID,
    actor_id: UUID | None = None,
) -> StudyAssignmentResponse:
    get_test_system(db, test_system_id, company_id=company_id)
    row = (
        db.query(StudyAssignment)
        .filter(
            StudyAssignment.id == assignment_id,
            StudyAssignment.company_id == company_id,
            StudyAssignment.test_system_id == test_system_id,
        )
        .first()
    )
    if row is None:
        _not_found("Study assignment")

    before = audit.snapshot(row)
    provided = data.model_dump(exclude_unset=True)
    check_not_before_birth(
        db,
        row.test_system,
        provided.get("initiated_on"),
        provided.get("closed_on"),
        company_id=company_id,
    )
    if provided.get("sponsor_id") is not None:
        _resolve_partner(db, provided["sponsor_id"], company_id=company_id)
    # A newly picked study or substance fills the blanks it implies, as on
    # create; what the row already says is left alone.
    # A retyped study name re-decides the link: linked when it is a Study
    # Radar number, plain text otherwise.
    if "study_number" in provided and "study_reference_id" not in provided:
        study = _study_by_number(db, provided["study_number"], company_id=company_id)
        provided["study_reference_id"] = study.id if study is not None else None
    links = {
        key: provided[key]
        for key in ("study_reference_id", "substance_id")
        if provided.get(key) is not None
    }
    if links:
        links.update(
            {
                "study_number": provided.get("study_number", row.study_number),
                "sponsor_id": provided.get("sponsor_id", row.sponsor_id),
                "substance_name": provided.get("substance_name", row.substance_name),
                "substance_type": provided.get("substance_type", row.substance_type),
            }
        )
        _fill_from_links(db, links, company_id=company_id)
        provided.update(links)
    # Check the dates the row will END UP with, not the ones that arrived —
    # closing a study sends only `closed_on`, and validating that alone against
    # nothing would let it land before an initiation date already on the row.
    _check_assignment_dates(
        provided.get("initiated_on", row.initiated_on),
        provided.get("closed_on", row.closed_on),
    )

    for field, value in provided.items():
        setattr(row, field, value)
    safe_commit(db)
    db.refresh(row)
    audit.log_update(
        db,
        company_id=company_id,
        test_system_id=test_system_id,
        actor_id=actor_id,
        label="Study record",
        before=before,
        row=row,
    )
    return _assignment_response(row)


def delete_study_assignment(
    db: Session,
    test_system_id: UUID,
    assignment_id: UUID,
    *,
    company_id: UUID,
    actor_id: UUID | None = None,
) -> None:
    get_test_system(db, test_system_id, company_id=company_id)
    row = (
        db.query(StudyAssignment)
        .filter(
            StudyAssignment.id == assignment_id,
            StudyAssignment.company_id == company_id,
            StudyAssignment.test_system_id == test_system_id,
        )
        .first()
    )
    if row is None:
        _not_found("Study assignment")
    before = audit.snapshot(row)
    db.delete(row)
    safe_commit(db)
    audit.log_delete(
        db,
        company_id=company_id,
        test_system_id=test_system_id,
        actor_id=actor_id,
        label="Study record",
        before=before,
    )


def applicable_vaccines_for(
    db: Session, species_id: UUID, *, company_id: UUID
) -> set[str] | None:
    """Which vaccine types this species is given, or None for "not narrowed".

    None rather than "all of them" on purpose: the caller has to decide what an
    unanswered question means, and for recording a dose it means "allow it".
    """
    policy = (
        db.query(SpeciesPolicy)
        .filter(
            SpeciesPolicy.company_id == company_id,
            SpeciesPolicy.species_id == species_id,
        )
        .first()
    )
    if policy is None or policy.applicable_vaccines is None:
        return None
    return set(policy.applicable_vaccines)


# ── Colony statuses ──────────────────────────────────────────────────────────


def list_colony_statuses(
    db: Session, *, company_id: UUID, include_inactive: bool = False
) -> list[ColonyStatusResponse]:
    query = db.query(ColonyStatus).filter(ColonyStatus.company_id == company_id)
    if not include_inactive:
        query = query.filter(ColonyStatus.is_active.is_(True))
    rows = query.order_by(ColonyStatus.sequence, ColonyStatus.name).all()
    return [ColonyStatusResponse.model_validate(r) for r in rows]


def create_colony_status(
    db: Session, data: ColonyStatusCreate, *, company_id: UUID
) -> ColonyStatusResponse:
    _refuse_duplicate_name(
        db,
        ColonyStatus,
        data.name,
        company_id=company_id,
        message=f"There is already a status named {data.name}.",
    )
    row = ColonyStatus(company_id=company_id, **data.model_dump())
    db.add(row)
    safe_commit(db)
    db.refresh(row)
    return ColonyStatusResponse.model_validate(row)


def update_colony_status(
    db: Session, status_id: UUID, data: ColonyStatusUpdate, *, company_id: UUID
) -> ColonyStatusResponse:
    row = _resolve_colony_status(db, status_id, company_id=company_id)
    _refuse_duplicate_name(
        db,
        ColonyStatus,
        data.model_dump(exclude_unset=True).get("name"),
        company_id=company_id,
        exclude_id=row.id,
        message=f"There is already a status named {data.name}.",
    )
    for field_name, value in data.model_dump(exclude_unset=True).items():
        setattr(row, field_name, value)
    safe_commit(db)
    db.refresh(row)
    return ColonyStatusResponse.model_validate(row)


def delete_colony_status(db: Session, status_id: UUID, *, company_id: UUID) -> None:
    """Refused while animals carry it.

    The FK is SET NULL, so the delete would succeed and quietly blank the
    status on every animal in that group — which reads as "nobody has said",
    not "somebody deleted the word".
    """
    row = _resolve_colony_status(db, status_id, company_id=company_id)
    in_use = (
        db.query(TestSystem.id)
        .filter(TestSystem.company_id == company_id, TestSystem.status_id == status_id)
        .first()
    )
    if in_use is not None:
        _conflict(
            "That status is in use by one or more test systems, so it cannot be deleted."
        )
    db.delete(row)
    safe_commit(db)


# ── Procedure types ──────────────────────────────────────────────────────────


def _resolve_procedure_type(
    db: Session, type_id: UUID, *, company_id: UUID
) -> ProcedureType:
    row = (
        db.query(ProcedureType)
        .filter(ProcedureType.id == type_id, ProcedureType.company_id == company_id)
        .first()
    )
    if row is None:
        _not_found("Procedure type")
    return row


def list_procedure_types(
    db: Session, *, company_id: UUID, include_inactive: bool = False
) -> list[ProcedureTypeResponse]:
    query = db.query(ProcedureType).filter(ProcedureType.company_id == company_id)
    if not include_inactive:
        query = query.filter(ProcedureType.is_active.is_(True))
    rows = query.order_by(ProcedureType.sequence, ProcedureType.name).all()
    return [ProcedureTypeResponse.model_validate(r) for r in rows]


def create_procedure_type(
    db: Session, data: ProcedureTypeCreate, *, company_id: UUID
) -> ProcedureTypeResponse:
    _refuse_duplicate_name(
        db,
        ProcedureType,
        data.name,
        company_id=company_id,
        message=f"There is already a procedure type named {data.name}.",
    )
    row = ProcedureType(company_id=company_id, **data.model_dump())
    db.add(row)
    safe_commit(db)
    db.refresh(row)
    return ProcedureTypeResponse.model_validate(row)


def update_procedure_type(
    db: Session, type_id: UUID, data: ProcedureTypeUpdate, *, company_id: UUID
) -> ProcedureTypeResponse:
    row = _resolve_procedure_type(db, type_id, company_id=company_id)
    _refuse_duplicate_name(
        db,
        ProcedureType,
        data.model_dump(exclude_unset=True).get("name"),
        company_id=company_id,
        exclude_id=row.id,
        message=f"There is already a procedure type named {data.name}.",
    )
    for field_name, value in data.model_dump(exclude_unset=True).items():
        setattr(row, field_name, value)
    safe_commit(db)
    db.refresh(row)
    return ProcedureTypeResponse.model_validate(row)


def delete_procedure_type(db: Session, type_id: UUID, *, company_id: UUID) -> None:
    """Refused while procedures carry it — the FK is SET NULL, so the delete
    would quietly blank the type on every one of them."""
    row = _resolve_procedure_type(db, type_id, company_id=company_id)
    in_use = (
        db.query(AnimalProcedure.id)
        .filter(
            AnimalProcedure.company_id == company_id,
            AnimalProcedure.procedure_type_id == type_id,
        )
        .first()
    )
    if in_use is not None:
        _conflict(
            "That procedure type is in use by one or more procedures, so it cannot "
            "be deleted."
        )
    db.delete(row)
    safe_commit(db)


# ── Vaccines ─────────────────────────────────────────────────────────────────

#: The addon's two vaccines, by the names staff use for them.
LEGACY_VACCINE_NAMES = {
    VaccineType.rabies: "Rabies",
    VaccineType.distemper_parvo: "Distemper/Parvo",
}


def resolve_vaccine(db: Session, vaccine_id: UUID, *, company_id: UUID) -> Vaccine:
    row = (
        db.query(Vaccine)
        .filter(Vaccine.id == vaccine_id, Vaccine.company_id == company_id)
        .first()
    )
    if row is None:
        _not_found("Vaccine")
    return row


def vaccine_for_legacy_type(
    db: Session, kind: VaccineType, *, company_id: UUID
) -> Vaccine:
    """The catalogue's row for one of the addon's two vaccines, made when the
    company has none: the seed, the Odoo import and a form that still sends
    the type all file under the same row. Flushes; the caller commits."""
    row = (
        db.query(Vaccine)
        .filter(Vaccine.company_id == company_id, Vaccine.legacy_type == kind)
        .order_by(Vaccine.created_at)
        .first()
    )
    if row is not None:
        return row
    name = LEGACY_VACCINE_NAMES[kind]
    # A vaccine somebody already added under the same name is that vaccine.
    row = (
        db.query(Vaccine)
        .filter(
            Vaccine.company_id == company_id,
            func.lower(Vaccine.name) == name.lower(),
        )
        .first()
    )
    if row is not None:
        row.legacy_type = kind
    else:
        row = Vaccine(
            company_id=company_id,
            name=name,
            legacy_type=kind,
            sequence=(list(LEGACY_VACCINE_NAMES).index(kind) + 1) * 10,
        )
        db.add(row)
    db.flush()
    return row


def list_vaccines(
    db: Session, *, company_id: UUID, include_inactive: bool = False
) -> list[VaccineResponse]:
    query = db.query(Vaccine).filter(Vaccine.company_id == company_id)
    if not include_inactive:
        query = query.filter(Vaccine.is_active.is_(True))
    rows = query.order_by(Vaccine.sequence, Vaccine.name).all()
    return [VaccineResponse.model_validate(r) for r in rows]


def create_vaccine(
    db: Session, data: VaccineCreate, *, company_id: UUID
) -> VaccineResponse:
    _refuse_duplicate_name(
        db,
        Vaccine,
        data.name,
        company_id=company_id,
        message=f"There is already a vaccine named {data.name}.",
    )
    row = Vaccine(company_id=company_id, **data.model_dump())
    db.add(row)
    safe_commit(db)
    db.refresh(row)
    return VaccineResponse.model_validate(row)


def update_vaccine(
    db: Session, vaccine_id: UUID, data: VaccineUpdate, *, company_id: UUID
) -> VaccineResponse:
    row = resolve_vaccine(db, vaccine_id, company_id=company_id)
    _refuse_duplicate_name(
        db,
        Vaccine,
        data.model_dump(exclude_unset=True).get("name"),
        company_id=company_id,
        exclude_id=row.id,
        message=f"There is already a vaccine named {data.name}.",
    )
    for field_name, value in data.model_dump(exclude_unset=True).items():
        setattr(row, field_name, value)
    safe_commit(db)
    db.refresh(row)
    return VaccineResponse.model_validate(row)


def delete_vaccine(db: Session, vaccine_id: UUID, *, company_id: UUID) -> None:
    """Refused while a vaccination names it: the record of what an animal
    was given outlives the list it was picked from. Deactivate it instead."""
    row = resolve_vaccine(db, vaccine_id, company_id=company_id)
    in_use = (
        db.query(func.count(Vaccination.id))
        .filter(
            Vaccination.company_id == company_id, Vaccination.vaccine_id == vaccine_id
        )
        .scalar()
        or 0
    )
    if in_use:
        _conflict(
            f"{row.name} is used by {in_use} vaccination"
            f"{'' if in_use == 1 else 's'}, so it cannot be deleted. "
            "Deactivate it instead."
        )
    db.delete(row)
    safe_commit(db)


# ── Locations ────────────────────────────────────────────────────────────────


def list_locations(
    db: Session, *, company_id: UUID, include_inactive: bool = False
) -> list[LocationResponse]:
    query = db.query(Location).filter(Location.company_id == company_id)
    if not include_inactive:
        query = query.filter(Location.is_active.is_(True))
    rows = query.order_by(Location.name).all()
    return [LocationResponse.model_validate(r) for r in rows]


def create_location(
    db: Session, data: LocationCreate, *, company_id: UUID
) -> LocationResponse:
    """Created inline from the animal form as well as from Configuration —
    which is what Odoo's `can_create="true"` on the field does. Somebody
    housing an animal in a cage the catalogue has not heard of should not have
    to leave the form to add it."""
    if data.room_id is not None:
        _resolve_room(db, data.room_id, company_id=company_id)
    _refuse_duplicate_name(
        db,
        Location,
        data.name,
        company_id=company_id,
        message=f"There is already a location named {data.name}.",
    )
    row = Location(company_id=company_id, **data.model_dump())
    db.add(row)
    safe_commit(db)
    db.refresh(row)
    return LocationResponse.model_validate(row)


def update_location(
    db: Session, location_id: UUID, data: LocationUpdate, *, company_id: UUID
) -> LocationResponse:
    row = _resolve_location(db, location_id, company_id=company_id)
    provided = data.model_dump(exclude_unset=True)
    if provided.get("room_id") is not None:
        _resolve_room(db, provided["room_id"], company_id=company_id)
    _refuse_duplicate_name(
        db,
        Location,
        provided.get("name"),
        company_id=company_id,
        exclude_id=row.id,
        message=f"There is already a location named {provided.get('name')}.",
    )
    for field_name, value in provided.items():
        setattr(row, field_name, value)
    safe_commit(db)
    db.refresh(row)
    return LocationResponse.model_validate(row)


def delete_location(db: Session, location_id: UUID, *, company_id: UUID) -> None:
    """Refused while animals are housed there or movements reference it.

    Both FKs are SET NULL. Deleting a cage would blank the location of every
    animal in it and hollow out the movement history that says where they came
    from, which is the one record that could have put them back.
    """
    from .models import CageMovement

    row = _resolve_location(db, location_id, company_id=company_id)

    housed = (
        db.query(TestSystem.id)
        .filter(
            TestSystem.company_id == company_id,
            TestSystem.location_id == location_id,
        )
        .first()
    )
    if housed is not None:
        _conflict(
            "Test systems are housed at that location. Move them out before "
            "deleting it."
        )

    moved = (
        db.query(CageMovement.id)
        .filter(
            CageMovement.company_id == company_id,
            or_(
                CageMovement.move_from_id == location_id,
                CageMovement.move_to_id == location_id,
            ),
        )
        .first()
    )
    if moved is not None:
        _conflict(
            "That location appears in recorded cage movements, so it cannot be deleted."
        )

    db.delete(row)
    safe_commit(db)


def _resolve_room(db: Session, room_id: UUID, *, company_id: UUID):
    """A facility room, when the tenant models rooms at all."""
    from api.v1.facility.models import Room

    room = (
        db.query(Room).filter(Room.id == room_id, Room.company_id == company_id).first()
    )
    if room is None:
        _not_found("Room")
    return room
