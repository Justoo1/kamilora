"""Test Management System — the colony of animals under test, and their records.

Ported from the Odoo addon `test_management_system` (models/models.py). A "test
system" is one animal: it arrives from a vendor, is weighed and examined, goes
on studies, and is either returned to the colony or dies. Everything else in
this module is a dated record hanging off one of those.

Three ports of the Odoo design were deliberately NOT made, each because the
original is wrong rather than merely old:

1. **Availability is not a column.** Odoo stores `is_available` and rewrites it
   on every animal from an `ir.cron` running every minute. It changes only when
   a study closes or an animal dies, so it is computed at read time here (see
   services.availability). The cron also searched `[('study_record','!=',False)]`,
   which means an animal that has never been on a study was never made
   available — that is the bug, not the feature.

2. **A weight is stored once.** Odoo carries `name` (kg) and `weight_grams`
   (g) on the same row, kept in step by a compute + inverse pair, with the unit
   flag living on the *animal*. Two numbers for one measurement is two chances
   to disagree. One canonical grams value here, plus the unit it was typed in
   so the UI can show it back the way it was entered.

3. **One vaccination table, not two.** `test.rabies_vac` and
   `test.distemper_parvo_vac` are byte-identical 80-line models in the addon.
   A `vaccine_type` discriminator takes the third vaccine without a migration.

The addon's Implant tab (`test.implant`, and `implant_date` on the animal) is
not here at all. The users removed the tab (the users' UPDATES list, 2026-09-14); the live
data held 19 implant checks, every one of an animal since deleted, and nine
implant dates, all on animals dead since 2020-09-26. Nii had the table and the
column dropped too (2026-11-08, migration 79edb48232c9).

Study references are text + a nullable UUID with no FK, exactly as
`facility.FacilityReservation` does it (facility/models.py:350) — Kamilora has no
`study` table yet; Study Radar is frontend mock data. When it ships a backend,
one migration adds both FKs.
"""

import enum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    Date,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.orm import relationship

from api.v1.chatter.mixin import Chattered
from api.v1.chatter.registry import register_chatter_model
from api.v1.study_radar.models import Study as RadarStudy
from api.v1.substance_tracker.models import Substance
from core.model import BaseModel


class Sex(str, enum.Enum):
    male = "male"
    female = "female"


class TriState(str, enum.Enum):
    """Odoo's `answers` selection — yes / no / not applicable.

    Three states rather than a Boolean because "not applicable" and "no" are
    different clinical answers, and a Boolean would collapse them into one.
    """

    yes = "yes"
    no = "no"
    na = "na"


class WeightUnit(str, enum.Enum):
    grams = "grams"
    kilograms = "kilograms"


class VaccineType(str, enum.Enum):
    rabies = "rabies"
    distemper_parvo = "distemper_parvo"


class IntervalUnit(str, enum.Enum):
    days = "days"
    weeks = "weeks"
    months = "months"
    years = "years"


class PainCategory(str, enum.Enum):
    """USDA pain and distress categories. B is the least severe, E the most.

    The ordering is what the reporting depends on: an animal's pain category
    for a period is the HIGHEST it experienced, not the most frequent. The
    addon computed the most frequent one under the label "Highest Pain
    Category" (models.py compute_highest_pain_cat) while its own report used
    the highest (report/pain_report.py) — two definitions of one concept.
    """

    b = "b"
    c = "c"
    d = "d"
    e = "e"


class SubstanceType(str, enum.Enum):
    controlled = "controlled"
    veterinary = "veterinary"
    test_article = "test_article"


class ExamAppearance(str, enum.Enum):
    normal = "normal"
    abnormal = "abnormal"


# ── Configuration ────────────────────────────────────────────────────────────
# Species itself is HR's (`hr_species`) — one species list per company, already
# referenced by facility and by hands-on training records. What the addon
# bolted onto its own species model (rest days, routine-check days) lives here
# instead, so no column of ours sits on an HR table.


class SpeciesPolicy(BaseModel):
    """Per-species rules this module needs and HR has no use for.

    All three intervals are nullable on purpose: blank is a real answer, and it
    is not the same as zero. A species with no policy row has never had the
    question asked; one with `rest_days_after_study = 0` has been asked and
    answered "no rest period". The availability service treats a missing value
    as zero days, and the dashboard flags species with no policy rather than
    letting them silently read as always-available.
    """

    __tablename__ = "tms_species_policies"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    # RESTRICT, not SET NULL: a policy with no species is meaningless, and the
    # row would silently stop applying to the animals it was written for.
    species_id = Column(
        UUID(as_uuid=True),
        ForeignKey("hr_species.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )

    # Days an animal rests after a study closes before it can be used again.
    rest_days_after_study = Column(Integer, nullable=True)
    # The same, after a study flagged as a routine health check — shorter,
    # because a routine check is not a dosing event.
    rest_days_after_routine_check = Column(Integer, nullable=True)
    # How long a physical exam stays current. The addon hardcoded 12 months in
    # `_compute_physical_due_date`; making it configurable is the point of
    # having the table at all.
    physical_interval_months = Column(Integer, nullable=True)

    # Which vaccines this species is given, as a list of VaccineType values.
    #
    # NULL means "not narrowed" and every type applies — so a tenant that never
    # opens this screen behaves exactly as before, and nothing needed
    # backfilling. An empty list means "asked and answered: none".
    #
    # This is the addon's `is_primate`, which computed
    # `species.name.lower() not in ['dog', 'cat', 'ferret']` and hid the Rabies
    # tab when true. A hardcoded list of three English species names decides
    # nothing correctly the first time somebody adds "Beagle Dog", "Canine" or
    # a species in another language — and it could only ever express one rule,
    # about one vaccine. Stored per species instead.
    applicable_vaccines = Column(ARRAY(String(32)), nullable=True)

    # The health-record types this species is not given, by the name the
    # record routes use ("vaccinations" for a rodent). Empty means every type
    # applies. Stored as the exceptions, not the list that applies, so a type
    # added later applies to every species until somebody says otherwise. An
    # animal that already has records of a type is still shown them
    # (`record_types.py`).
    not_applicable_record_types = Column(
        ARRAY(String(32)), nullable=False, default=list, server_default="{}"
    )

    # What this module calls the species. "Non-Human Primate is supposed to be
    # labelled as Marmoset" — but the species list is HR's, shared with training
    # and facility bookings, and renaming it there is how the label got undone
    # before. NULL means HR's name is used as it is.
    display_name = Column(String(128), nullable=True)
    # How this species' weights are shown: grams for marmosets, kilograms for
    # dogs. Weights are stored in grams whatever this says. NULL reads as
    # kilograms, which is what every screen showed before the column existed.
    # Always stored, kg unless the species is weighed in grams: "kg (default)"
    # used to save nothing, and the policy reopened blank (QA, 2026-10-12).
    weight_unit = Column(
        Enum(WeightUnit, name="tms_weight_unit", native_enum=True),
        nullable=False,
        default=WeightUnit.kilograms,
        server_default=WeightUnit.kilograms.value,
    )

    species = relationship("Species", foreign_keys=[species_id])

    __table_args__ = (
        UniqueConstraint(
            "company_id", "species_id", name="uq_tms_species_policy_per_company"
        ),
        CheckConstraint(
            "rest_days_after_study IS NULL OR rest_days_after_study >= 0",
            name="ck_tms_species_policy_rest_days_non_negative",
        ),
        CheckConstraint(
            "rest_days_after_routine_check IS NULL "
            "OR rest_days_after_routine_check >= 0",
            name="ck_tms_species_policy_routine_days_non_negative",
        ),
        CheckConstraint(
            "physical_interval_months IS NULL OR physical_interval_months > 0",
            name="ck_tms_species_policy_physical_months_positive",
        ),
    )


class Strain(BaseModel):
    """A strain within a species (Beagle, Sprague-Dawley, Cynomolgus).

    Odoo's `study.species.strain` lives in the `study_tracker` addon, which Kamilora
    does not have. Kept here rather than in HR because HR's species catalog
    exists to certify handler competency — nobody is trained "on Sprague-Dawley".
    """

    __tablename__ = "tms_strains"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    species_id = Column(
        UUID(as_uuid=True),
        ForeignKey("hr_species.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    name = Column(String(255), nullable=False, index=True)
    is_active = Column(Boolean, nullable=False, default=True)

    species = relationship("Species", foreign_keys=[species_id])

    __table_args__ = (
        UniqueConstraint(
            "company_id", "species_id", "name", name="uq_tms_strain_name_per_species"
        ),
    )


class ExamPart(BaseModel):
    """A body part or category a physical exam records a finding against.

    Seeded from the addon's `data/parts_data.xml` (eight rows). The addon also
    shipped `data/organ_data.xml` — byte-identical, same XML ids, and not in the
    manifest — which is not ported.
    """

    __tablename__ = "tms_exam_parts"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    name = Column(String(255), nullable=False, index=True)
    sequence = Column(Integer, nullable=False, default=0)
    is_active = Column(Boolean, nullable=False, default=True)

    __table_args__ = (
        UniqueConstraint(
            "company_id", "name", name="uq_tms_exam_part_name_per_company"
        ),
    )


class ColonyStatus(BaseModel):
    """What an animal is FOR — Breeder, Stock, Retired Breeder, Stud, Reserved,
    Breeder (Pregnant), Breeder (With Litter).

    A catalogue rather than an enum: these are breeding-colony roles and every
    colony names them differently, so a new one must not need a migration.

    Distinct from availability, which is derived (see `derived.availability_for`)
    and answers a different question — this says what the animal is kept for,
    availability says whether it can go on a study today. Both are shown, and
    they are labelled differently so nobody reads them as the same thing.
    """

    __tablename__ = "tms_colony_statuses"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    name = Column(String(128), nullable=False, index=True)
    sequence = Column(Integer, nullable=False, default=0)
    is_active = Column(Boolean, nullable=False, default=True)

    __table_args__ = (
        UniqueConstraint(
            "company_id", "name", name="uq_tms_colony_status_name_per_company"
        ),
    )


class Location(BaseModel):
    """Where an animal is housed — a cage, rack, pen or run.

    The colony's own catalogue, not `facility_rooms`: a facility room is
    booking-sized and several animals share one, so "which cage" would be lost.
    `room_id` links a location to the room it sits in when the tenant wants
    that, and is nullable because plenty of colonies never model rooms at all.

    Created inline from the animal form, which is what Odoo's
    `can_create="true"` on the field does.
    """

    __tablename__ = "tms_locations"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    name = Column(String(128), nullable=False, index=True)
    # SET NULL rather than RESTRICT: losing the room a cage sits in is a
    # nuisance, losing the cage an animal is in is a lost animal.
    room_id = Column(
        UUID(as_uuid=True),
        ForeignKey("facility_rooms.id", ondelete="SET NULL"),
        nullable=True,
    )
    notes = Column(Text, nullable=True)
    is_active = Column(Boolean, nullable=False, default=True)

    __table_args__ = (
        UniqueConstraint("company_id", "name", name="uq_tms_location_name_per_company"),
    )


class ProcedureType(BaseModel):
    """What was done to an animal — Microchip check, Blood draw, Nail trim.

    The live Odoo build keeps a Procedure Types menu for the same reason the
    colony statuses are a catalogue: every colony names these differently and
    a new one must not need a migration.
    """

    __tablename__ = "tms_procedure_types"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    name = Column(String(128), nullable=False, index=True)
    sequence = Column(Integer, nullable=False, default=0)
    is_active = Column(Boolean, nullable=False, default=True)

    __table_args__ = (
        UniqueConstraint(
            "company_id", "name", name="uq_tms_procedure_type_name_per_company"
        ),
    )


class Vaccine(BaseModel):
    """A vaccine the colony gives: Rabies, Distemper/Parvo, Bordetella.

    A catalogue, as procedure types are: the addon knew two vaccines because
    it had two tables, and staff could not say which one an animal had been
    given, or record a third (user feedback, 2026-11-18).

    `legacy_type` marks the two the addon knew. The Odoo import files its
    Rabies and Distemper rows under them, and a species policy's
    `applicable_vaccines` still names them; a vaccine added here has none.
    """

    __tablename__ = "tms_vaccines"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    name = Column(String(128), nullable=False, index=True)
    legacy_type = Column(
        Enum(VaccineType, name="tms_vaccine_type", native_enum=True), nullable=True
    )
    sequence = Column(Integer, nullable=False, default=0)
    is_active = Column(Boolean, nullable=False, default=True)

    __table_args__ = (
        UniqueConstraint("company_id", "name", name="uq_tms_vaccine_name_per_company"),
    )


# ── The test system ──────────────────────────────────────────────────────────


class TestSystem(Chattered, BaseModel):
    """One animal under test.

    Chatter-enabled, which is what replaces the addon's `test.comment` table —
    dated free-text notes with no author. A chatter thread gives the note an
    author, followers, and automatic tracking of the fields below.
    """

    __tablename__ = "tms_test_systems"
    __chatter_model__ = "tms.test_system"
    # Changes to the animal are written onto its thread by this module
    # (`audit.log_update`, from `update_test_system`), not by Chatter's own
    # tracking: that wrote a location or a status as its database id
    # ("Location: 85659f26-… → 210aa6cf-…"), which nobody reading the thread
    # could use (Nii's how-to dry run, 2026-10-12).
    __chatter_track__: dict = {}

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    # The ID number staff read off the cage card. Drawn from the `tsys`
    # sequence when not supplied, but writable: animals arrive with a vendor's
    # own numbering and the colony keeps it.
    name = Column(String(64), nullable=False, index=True)

    species_id = Column(
        UUID(as_uuid=True),
        ForeignKey("hr_species.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    strain_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tms_strains.id", ondelete="SET NULL"),
        nullable=True,
    )
    sex = Column(Enum(Sex, name="tms_sex", native_enum=True), nullable=True)

    # What the animal is kept FOR. Not availability, which is derived — see
    # ColonyStatus.
    status_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tms_colony_statuses.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # Where it is housed now. Cage Movements records how it got there; this is
    # the answer to "where is it", which a movement history alone makes
    # everybody derive by hand.
    location_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tms_locations.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    date_of_birth = Column(Date, nullable=True)
    date_of_arrival = Column(Date, nullable=True)
    date_of_death = Column(Date, nullable=True)

    vendor_id = Column(
        UUID(as_uuid=True),
        ForeignKey("partners.id", ondelete="SET NULL"),
        nullable=True,
    )
    # The purchase order the animal arrived on, as the paperwork gives it.
    # Text, not a link: most of the colony was ordered before Kamilora held the
    # orders. Intake from a Kamilora purchase order fills it with the order's
    # number.
    po_number = Column(String(64), nullable=True, index=True)

    # The microchip number. Nullable, but the weight importer matches on it, so
    # a colony that imports weights keeps it populated.
    chip_id = Column(String(64), nullable=True, index=True)
    # The parents' chips. Plain text, not FKs: a dam or sire is very often an
    # animal this colony never held, and a foreign key would make the parentage
    # of every purchased animal unrecordable.
    maternal_chip_id = Column(String(64), nullable=True)
    paternal_chip_id = Column(String(64), nullable=True)
    # NULL is "not recorded", which is not the same as "no". An animal whose
    # origin nobody wrote down is not an animal that was bought in.
    born_in_house = Column(Boolean, nullable=True)

    is_protein_dosed = Column(
        Enum(TriState, name="tms_tristate", native_enum=True), nullable=True
    )
    is_surgery_attempted = Column(
        Enum(TriState, name="tms_tristate", native_enum=True), nullable=True
    )

    temperament = Column(Text, nullable=True)
    additional_notes = Column(Text, nullable=True)

    # Soft archive (the addon's `active`). An animal is never hard-deleted by
    # ordinary use — its weights and exam history are the colony's record.
    is_active = Column(Boolean, nullable=False, default=True, index=True)

    species = relationship("Species", foreign_keys=[species_id], lazy="joined")
    strain = relationship("Strain", foreign_keys=[strain_id], lazy="joined")
    vendor = relationship("Partner", foreign_keys=[vendor_id], lazy="joined")
    status = relationship("ColonyStatus", foreign_keys=[status_id], lazy="joined")
    location = relationship("Location", foreign_keys=[location_id], lazy="joined")

    weights = relationship(
        "Weight",
        back_populates="test_system",
        passive_deletes=True,
        cascade="all, delete-orphan",
    )
    temperatures = relationship(
        "Temperature",
        back_populates="test_system",
        passive_deletes=True,
        cascade="all, delete-orphan",
    )
    study_assignments = relationship(
        "StudyAssignment",
        back_populates="test_system",
        passive_deletes=True,
        cascade="all, delete-orphan",
    )
    vaccinations = relationship(
        "Vaccination",
        back_populates="test_system",
        passive_deletes=True,
        cascade="all, delete-orphan",
    )
    physical_exams = relationship(
        "PhysicalExam",
        back_populates="test_system",
        passive_deletes=True,
        cascade="all, delete-orphan",
    )
    dental_records = relationship(
        "DentalRecord",
        back_populates="test_system",
        passive_deletes=True,
        cascade="all, delete-orphan",
    )
    blood_work = relationship(
        "BloodWork",
        back_populates="test_system",
        passive_deletes=True,
        cascade="all, delete-orphan",
    )
    wormings = relationship(
        "Worming",
        back_populates="test_system",
        passive_deletes=True,
        cascade="all, delete-orphan",
    )
    tb_tests = relationship(
        "TbTest",
        back_populates="test_system",
        passive_deletes=True,
        cascade="all, delete-orphan",
    )
    fecal_tests = relationship(
        "FecalTest",
        back_populates="test_system",
        passive_deletes=True,
        cascade="all, delete-orphan",
    )
    procedures = relationship(
        "AnimalProcedure",
        back_populates="test_system",
        passive_deletes=True,
        cascade="all, delete-orphan",
    )
    supplementations = relationship(
        "Supplementation",
        back_populates="test_system",
        passive_deletes=True,
        cascade="all, delete-orphan",
    )
    veterinary_treatments = relationship(
        "VeterinaryTreatment",
        back_populates="test_system",
        passive_deletes=True,
        cascade="all, delete-orphan",
    )
    birth_records = relationship(
        "BirthRecord",
        back_populates="test_system",
        passive_deletes=True,
        cascade="all, delete-orphan",
    )
    cage_movements = relationship(
        "CageMovement",
        back_populates="test_system",
        passive_deletes=True,
        cascade="all, delete-orphan",
    )
    notable_events = relationship(
        "NotableEvent",
        back_populates="test_system",
        passive_deletes=True,
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        # One animal per ID number within a species, and per chip ID, ignoring
        # case and stray spaces (migration 6d1f3b8a2c47; QA, 2026-10-12). Per
        # species since e7a9c1d3f5b6: the colony numbers each species on its
        # own, so hamster 1001 and rabbit 1001 are two animals.
        Index(
            "uq_tms_test_systems_name_ci",
            "company_id",
            "species_id",
            text("lower(name)"),
            unique=True,
        ),
        Index(
            "uq_tms_test_systems_chip_ci",
            "company_id",
            text("lower(trim(chip_id))"),
            unique=True,
            postgresql_where=text("chip_id IS NOT NULL AND trim(chip_id) <> ''"),
        ),
        Index("ix_tms_test_systems_company_species", "company_id", "species_id"),
        # The availability and dashboard queries both filter on "alive and not
        # archived" before anything else.
        Index("ix_tms_test_systems_company_alive", "company_id", "date_of_death"),
        # The list filters and sorts on the arrival date.
        Index("ix_tms_test_systems_company_arrival", "company_id", "date_of_arrival"),
        CheckConstraint(
            "date_of_death IS NULL OR date_of_birth IS NULL "
            "OR date_of_death >= date_of_birth",
            name="ck_tms_test_system_death_after_birth",
        ),
    )


register_chatter_model(
    TestSystem,
    app_name="test_management",
    title_field="name",
    label="Test System",
)


# ── Measurements ─────────────────────────────────────────────────────────────


class Weight(BaseModel):
    """One dated weighing.

    Stored in grams, always. The addon kept kilograms in `name` and grams in
    `weight_grams`, synchronised by a compute/inverse pair whose direction was
    decided by a flag on the *animal* — so changing that flag silently rewrote
    the meaning of every historical row. `unit_entered` records how the number
    was typed so the UI can show it back unchanged, without the stored value
    ever depending on it.
    """

    __tablename__ = "tms_weights"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    test_system_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tms_test_systems.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    grams = Column(Numeric(14, 4), nullable=False)
    unit_entered = Column(
        Enum(WeightUnit, name="tms_weight_unit", native_enum=True),
        nullable=False,
        default=WeightUnit.kilograms,
    )
    weighed_on = Column(Date, nullable=False, index=True)
    recorded_by_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    # No equipment registry exists in Kamilora, so the addon's FK to
    # `maintenance.equipment` becomes free text. STUB: point this at a real
    # asset record if an equipment module ever lands.
    scale_reference = Column(String(128), nullable=True)
    # Body condition score, 1–5 in half steps, taken with the weight. Staff had
    # been typing "BCS 3.5" into the comment for want of a field.
    bcs_score = Column(Numeric(2, 1), nullable=True)
    comment = Column(Text, nullable=True)

    test_system = relationship("TestSystem", back_populates="weights")
    recorded_by = relationship("User", foreign_keys=[recorded_by_id])

    __table_args__ = (
        # The "current weight" read is (test system, date desc, created_at
        # desc) — see services.current_weight. Odoo took the last row by
        # insertion order, so a backdated entry became "current".
        Index(
            "ix_tms_weights_current",
            "company_id",
            "test_system_id",
            "weighed_on",
            "created_at",
        ),
        CheckConstraint("grams > 0", name="ck_tms_weight_positive"),
        CheckConstraint(
            "bcs_score IS NULL OR (bcs_score >= 1 AND bcs_score <= 5 "
            "AND (bcs_score * 2) = floor(bcs_score * 2))",
            name="ck_tms_weight_bcs_half_steps",
        ),
    )


class Temperature(BaseModel):
    """One dated body-temperature reading, in degrees Celsius."""

    __tablename__ = "tms_temperatures"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    test_system_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tms_test_systems.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    degrees_c = Column(Numeric(8, 3), nullable=False)
    taken_on = Column(Date, nullable=False, index=True)
    recorded_by_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    # Free text for the same reason as Weight.scale_reference.
    device_reference = Column(String(128), nullable=True)
    comment = Column(Text, nullable=True)

    test_system = relationship("TestSystem", back_populates="temperatures")
    recorded_by = relationship("User", foreign_keys=[recorded_by_id])

    __table_args__ = (
        Index(
            "ix_tms_temperatures_latest",
            "company_id",
            "test_system_id",
            "taken_on",
            "created_at",
        ),
    )


# ── Study assignment ─────────────────────────────────────────────────────────


class StudyAssignment(BaseModel):
    """This animal was on this study, for this long, at this pain category.

    The study itself is referenced by number as text plus a nullable UUID with
    no FK — Kamilora has no `study` table, and this is the same shape
    `FacilityReservation` already uses so both converge in one migration when
    Study Radar ships a backend.

    Dates are stored, not derived. Odoo computed the close date by regexing a
    number out of a free-text duration name and adding
    `timedelta(weeks=n * 4.34524)` for months, behind
    `if 'week' or 'weeks' in duration` — which is always true, so every
    duration was treated as weeks first and then sometimes overwritten.
    """

    __tablename__ = "tms_study_assignments"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    test_system_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tms_test_systems.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # "Name of the Study Date" on the form — the study's own identifier.
    study_number = Column(String(64), nullable=False, index=True)
    # The addon's `study_id` date. Distinct from initiation: a study can be
    # dated and scheduled long before the animal is first dosed on it.
    study_date = Column(Date, nullable=True)
    # No FK by design — see the class docstring and facility/models.py:350.
    # Study Radar's study, when the record was made from one. Odoo linked
    # `test.study` to its `study` model; Kamilora has `sr_study`. SET NULL so a
    # study removed there leaves the animal's history — and the study number
    # typed alongside — intact. Nothing in Study Radar points back.
    study_reference_id = Column(
        UUID(as_uuid=True),
        ForeignKey("sr_study.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # Substance Tracker's article, when picked from its register. The typed
    # name stays beside it for the import and for substances the register
    # does not hold.
    substance_id = Column(
        UUID(as_uuid=True),
        ForeignKey("st_substance.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    sponsor_id = Column(
        UUID(as_uuid=True),
        ForeignKey("partners.id", ondelete="SET NULL"),
        nullable=True,
    )
    dose_route = Column(String(128), nullable=True)
    substance_type = Column(
        Enum(SubstanceType, name="tms_substance_type", native_enum=True), nullable=True
    )
    # The substance catalogs (`test_substance`, `controlled_substance`,
    # `veterinary_medicine`) live in Odoo's study_tracker addon, which Kamilora does
    # not have. Free text until something owns them.
    substance_name = Column(String(255), nullable=True)

    initiated_on = Column(Date, nullable=True)
    closed_on = Column(Date, nullable=True, index=True)
    pain_category = Column(
        Enum(PainCategory, name="tms_pain_category", native_enum=True), nullable=True
    )
    # A routine health check is not a dosing event, and rests the animal for a
    # shorter period (SpeciesPolicy.rest_days_after_routine_check).
    is_routine_check = Column(Boolean, nullable=False, default=False)

    test_system = relationship("TestSystem", back_populates="study_assignments")
    sponsor = relationship("Partner", foreign_keys=[sponsor_id], lazy="joined")
    study = relationship(RadarStudy, foreign_keys=[study_reference_id], lazy="joined")
    substance = relationship(Substance, foreign_keys=[substance_id], lazy="joined")

    __table_args__ = (
        # Availability reads the most recently closed assignment per animal.
        Index(
            "ix_tms_study_assignments_latest_close",
            "company_id",
            "test_system_id",
            "closed_on",
        ),
        CheckConstraint(
            "closed_on IS NULL OR initiated_on IS NULL OR closed_on >= initiated_on",
            name="ck_tms_study_assignment_close_after_start",
        ),
    )


# ── Health records ───────────────────────────────────────────────────────────


class Vaccination(BaseModel):
    """One dated vaccination: which vaccine, who gave it, when the next is due.

    `next_due_on` is entered (user feedback, 2026-11-18) and optional: a
    one-off vaccine has nothing coming due. The due-date report, the list and
    the nightly digest filter and sort on it. Rows from before the change, and
    rows from the Odoo import, also hold the interval it was worked out from.
    """

    __tablename__ = "tms_vaccinations"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    test_system_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tms_test_systems.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    # Which vaccine. NULL only on rows nobody named one for.
    vaccine_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tms_vaccines.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    # The addon's two vaccines, kept in step with `vaccine.legacy_type` by the
    # service: a species policy and the Odoo import's parity check read it.
    vaccine_type = Column(
        Enum(VaccineType, name="tms_vaccine_type", native_enum=True), nullable=True
    )
    given_on = Column(Date, nullable=False)
    # How the due date was worked out, on rows that had one worked out.
    interval_count = Column(Integer, nullable=True)
    interval_unit = Column(
        Enum(IntervalUnit, name="tms_interval_unit", native_enum=True),
        nullable=True,
    )
    next_due_on = Column(Date, nullable=True, index=True)
    administered_by_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    comment = Column(Text, nullable=True)

    # No "notified" flag, deliberately. Odoo carried `sent` because its cron
    # fired a one-shot message when the gap was exactly 14 days; the digest
    # here is a daily list of what is outstanding, and repeating while an item
    # stays outstanding is the point of it. A flag would have to be read to
    # earn its place, and reading it would stop the overdue ones nagging.
    test_system = relationship("TestSystem", back_populates="vaccinations")
    vaccine = relationship("Vaccine", foreign_keys=[vaccine_id], lazy="joined")
    administered_by = relationship("User", foreign_keys=[administered_by_id])

    __table_args__ = (
        Index(
            "ix_tms_vaccinations_latest",
            "company_id",
            "test_system_id",
            "vaccine_type",
            "given_on",
        ),
        Index("ix_tms_vaccinations_due", "company_id", "next_due_on"),
        CheckConstraint(
            "interval_count IS NULL OR interval_count > 0",
            name="ck_tms_vaccination_interval_positive",
        ),
        CheckConstraint(
            "next_due_on IS NULL OR next_due_on >= given_on",
            name="ck_tms_vaccination_due_after_given",
        ),
    )


class PhysicalExam(BaseModel):
    """A dated physical examination, with a finding per body part.

    Countersigning is a separate duty from performing: the reviewer must hold
    `review_exam` and must not be the examiner. Odoo's `mark_reveiwed` wrote
    the current uid unconditionally, so an examiner could review their own
    work. Once reviewed the exam and its findings are frozen.
    """

    __tablename__ = "tms_physical_exams"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    test_system_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tms_test_systems.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    examined_on = Column(Date, nullable=False, index=True)
    examiner_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    assisted_by_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    reviewed_by_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    reviewed_on = Column(Date, nullable=True)
    comment = Column(Text, nullable=True)

    # The Odoo form's selects and two vitals (Nii, 2026-10-09). Allowed values
    # live in schemas.py: body condition 1–5 in half steps; mucous membrane
    # pink / pale / other; hydration normal / tacky / other; every system
    # normal / abnormal. Exams recorded before this carry per-part findings
    # instead (`findings`), which stay readable.
    body_condition = Column(String(8), nullable=True)
    mucous_membrane = Column(String(16), nullable=True)
    hydration = Column(String(16), nullable=True)
    heart_rate = Column(Numeric(8, 2), nullable=True)
    respiratory_rate = Column(Numeric(8, 2), nullable=True)
    integumentary = Column(String(16), nullable=True)
    face = Column(String(16), nullable=True)
    ears = Column(String(16), nullable=True)
    eyes = Column(String(16), nullable=True)
    respiratory_system = Column(String(16), nullable=True)
    cardiovascular_system = Column(String(16), nullable=True)
    lymph_nodes = Column(String(16), nullable=True)
    abdominal_palpation = Column(String(16), nullable=True)
    musculoskeletal = Column(String(16), nullable=True)
    reproductive_system = Column(String(16), nullable=True)

    test_system = relationship("TestSystem", back_populates="physical_exams")
    examiner = relationship("User", foreign_keys=[examiner_id])
    assisted_by = relationship("User", foreign_keys=[assisted_by_id])
    reviewed_by = relationship("User", foreign_keys=[reviewed_by_id])
    findings = relationship(
        "PhysicalExamFinding",
        back_populates="exam",
        passive_deletes=True,
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        Index(
            "ix_tms_physical_exams_latest",
            "company_id",
            "test_system_id",
            "examined_on",
        ),
        # Reviewer and review date are set together or not at all — a review
        # date with nobody attached to it is not a review.
        CheckConstraint(
            "(reviewed_by_id IS NULL) = (reviewed_on IS NULL)",
            name="ck_tms_physical_exam_review_complete",
        ),
        CheckConstraint(
            "reviewed_by_id IS NULL OR examiner_id IS NULL "
            "OR reviewed_by_id <> examiner_id",
            name="ck_tms_physical_exam_reviewer_not_examiner",
        ),
    )


class PhysicalExamFinding(BaseModel):
    """One body part's result within a physical exam.

    The description is free text. Odoo had a `physical.comment` lookup table —
    a `Text` column, unscoped by body part — which in practice becomes a
    dropdown of thousands of one-off sentences. If a controlled vocabulary is
    wanted it should be scoped per part, which Odoo's was not.
    """

    __tablename__ = "tms_physical_exam_findings"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    exam_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tms_physical_exams.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    part_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tms_exam_parts.id", ondelete="RESTRICT"),
        nullable=False,
    )
    appearance = Column(
        Enum(ExamAppearance, name="tms_exam_appearance", native_enum=True),
        nullable=False,
    )
    description = Column(Text, nullable=True)

    exam = relationship("PhysicalExam", back_populates="findings")
    part = relationship("ExamPart", foreign_keys=[part_id], lazy="joined")

    __table_args__ = (
        UniqueConstraint("exam_id", "part_id", name="uq_tms_exam_finding_per_part"),
    )


class DentalRecord(BaseModel):
    """A dated dental record: what was done, and why.

    The users replaced "Next dental due date / Date completed / Dental
    required?" with "Date / Reason / Comments" (the users' UPDATES list, 2026-09-14), and
    with that dental stopped being something the Due list tracks.
    """

    __tablename__ = "tms_dental_records"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    test_system_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tms_test_systems.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    recorded_on = Column(Date, nullable=False, index=True)
    # Free text with the earlier reasons offered as suggestions — "a drop down
    # or type in section", in the users' words.
    reason = Column(String(255), nullable=True)
    comment = Column(Text, nullable=True)

    test_system = relationship("TestSystem", back_populates="dental_records")


class BloodWork(BaseModel):
    """A dated blood collection.

    The addon's `test.blood_work` carried a date and a comment and nothing
    else. A draw is a clinical event with a volume, a site and a reason, and
    the colony is asked all three — "how much came out of this animal and how
    often" is the question the record exists to answer, and a comment field
    cannot be totalled.
    """

    __tablename__ = "tms_blood_work"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )

    test_system_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tms_test_systems.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    drawn_on = Column(Date, nullable=False, index=True)
    # Millilitres. Numeric, not free text, because the running total per animal
    # is what governs how soon it may be bled again.
    quantity_ml = Column(Numeric(10, 3), nullable=True)
    vein_used = Column(String(128), nullable=True)
    purpose = Column(String(255), nullable=True)
    comment = Column(Text, nullable=True)
    drawn_by_id = Column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )

    test_system = relationship("TestSystem", back_populates="blood_work")
    drawn_by = relationship("User", foreign_keys=[drawn_by_id])

    __table_args__ = (
        CheckConstraint(
            "quantity_ml IS NULL OR quantity_ml > 0",
            name="ck_tms_blood_work_quantity_positive",
        ),
    )


# ── The rest of the health record ────────────────────────────────────────────
# Nine tables that are all the same shape: a dated line belonging to one animal.
# They are separate tables rather than one `event` table with a `kind` column
# because each carries fields the others have no use for — a worming has a
# duration, a TB test has three timed readings, a birth has five counts — and a
# shared table would be mostly NULL with a discriminator deciding which
# quarter of it to read.


class Worming(BaseModel):
    """A dated worming, and how long the cover lasts."""

    __tablename__ = "tms_wormings"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )
    test_system_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tms_test_systems.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    wormed_on = Column(Date, nullable=False, index=True)
    # Same (count, unit) pair as a vaccination interval, and the same reason:
    # months and years are calendar arithmetic, not 30-day approximations.
    duration_count = Column(Integer, nullable=True)
    duration_unit = Column(
        Enum(IntervalUnit, name="tms_interval_unit", native_enum=True), nullable=True
    )
    medication = Column(String(255), nullable=True)
    comment = Column(Text, nullable=True)
    performed_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    test_system = relationship("TestSystem", back_populates="wormings")
    performed_by = relationship("User", foreign_keys=[performed_by_id])

    __table_args__ = (
        CheckConstraint(
            "duration_count IS NULL OR duration_count > 0",
            name="ck_tms_worming_duration_positive",
        ),
    )


class TbTest(BaseModel):
    """A tuberculin test, read at 24, 48 and 72 hours.

    Three readings rather than one result: the test IS the sequence, and a
    single field would lose which reading a grading belongs to.
    """

    __tablename__ = "tms_tb_tests"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )
    test_system_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tms_test_systems.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    tested_on = Column(Date, nullable=False, index=True)
    medication = Column(String(255), nullable=True)
    # Under the medication, as the users asked: which vial, when it expires,
    # how much was given.
    lot_number = Column(String(128), nullable=True)
    expiration_date = Column(Date, nullable=True)
    dose = Column(String(128), nullable=True)
    # The injection SITE (e.g. "Left eyelid"), not a cage — the form calls it
    # Location, so the label does too, but it is not `tms_locations`.
    location = Column(String(128), nullable=True)
    performed_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    comment = Column(Text, nullable=True)

    test_system = relationship("TestSystem", back_populates="tb_tests")
    performed_by = relationship("User", foreign_keys=[performed_by_id])
    # Several Observation · Grading lines at each of 24, 48 and 72 hours, as the
    # live form takes them (evidence/live-screenshots/05). One text field per
    # hour, which is what this held before, lost which reading a grading
    # belonged to.
    readings = relationship(
        "TbReading",
        back_populates="tb_test",
        order_by="TbReading.hours, TbReading.sequence",
        passive_deletes=True,
        cascade="all, delete-orphan",
    )


class TbReading(BaseModel):
    """One observation at one reading time of a TB test."""

    __tablename__ = "tms_tb_readings"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )
    tb_test_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tms_tb_tests.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    hours = Column(Integer, nullable=False)
    observation = Column(Text, nullable=True)
    grading = Column(String(64), nullable=True)
    sequence = Column(Integer, nullable=False, default=0)

    tb_test = relationship("TbTest", back_populates="readings")

    __table_args__ = (
        CheckConstraint("hours IN (24, 48, 72)", name="ck_tms_tb_reading_hours"),
    )


class FecalTest(BaseModel):
    """A dated faecal result."""

    __tablename__ = "tms_fecal_tests"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )
    test_system_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tms_test_systems.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    tested_on = Column(Date, nullable=False, index=True)
    result = Column(String(255), nullable=True)
    comments = Column(Text, nullable=True)

    test_system = relationship("TestSystem", back_populates="fecal_tests")


class AnimalProcedure(BaseModel):
    """A dated procedure on an animal, and why it was done.

    `AnimalProcedure`, not `Procedure`: SOP Tracker already has a `Procedure`
    (a step in a written procedure), and SQLAlchemy resolves relationship
    strings against one shared registry — two classes of the same name make
    every `relationship("Procedure")` in the app ambiguous, including SOP's.
    The table is still `tms_procedures`.
    """

    __tablename__ = "tms_procedures"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )
    test_system_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tms_test_systems.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    performed_on = Column(Date, nullable=False, index=True)
    # The catalogue entry, when picked. The text stays for what was typed
    # before the catalogue existed and for the Odoo import.
    procedure_type_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tms_procedure_types.id", ondelete="SET NULL"),
        nullable=True,
    )
    procedure_type = Column(String(255), nullable=True)
    reason = Column(Text, nullable=True)
    performed_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    test_system = relationship("TestSystem", back_populates="procedures")
    performed_by = relationship("User", foreign_keys=[performed_by_id])
    procedure_type_ref = relationship(
        "ProcedureType", foreign_keys=[procedure_type_id], lazy="joined"
    )


class Supplementation(BaseModel):
    """A dated supplement."""

    __tablename__ = "tms_supplementations"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )
    test_system_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tms_test_systems.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    given_on = Column(Date, nullable=False, index=True)
    supplement_given = Column(String(255), nullable=True)
    comment = Column(Text, nullable=True)

    test_system = relationship("TestSystem", back_populates="supplementations")


class VeterinaryTreatment(BaseModel):
    """A dated treatment: what was prescribed, how often, and why.

    The users' renames (the users' UPDATES list, 2026-09-14) were moves, not relabels —
    Reason → Prescribed, Treatment → Frequency, Treatment Medication →
    Reason — so the columns are named for what they now hold.
    """

    __tablename__ = "tms_veterinary_treatments"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )
    test_system_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tms_test_systems.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    treated_on = Column(Date, nullable=False, index=True)
    prescribed = Column(String(255), nullable=True)
    frequency = Column(String(255), nullable=True)
    reason = Column(Text, nullable=True)
    comment = Column(Text, nullable=True)
    treated_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    test_system = relationship("TestSystem", back_populates="veterinary_treatments")
    treated_by = relationship("User", foreign_keys=[treated_by_id])


class BirthRecord(BaseModel):
    """A litter, and what became of it.

    The four outcome counts are separate columns rather than one "losses"
    figure: stillborn, found dead and euthanised are different events with
    different reporting consequences, and adding them together loses the
    distinction the regulator asks about.
    """

    __tablename__ = "tms_birth_records"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )
    test_system_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tms_test_systems.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    born_on = Column(Date, nullable=False, index=True)
    # Free text: a sire is very often an animal this colony never held, so a
    # foreign key would make most parentage unrecordable.
    sire = Column(String(255), nullable=True)
    total_birth = Column(Integer, nullable=True)
    number = Column(Integer, nullable=True)
    # A toggle, not a count (Nii, 2026-10-09): were any born stillborn.
    born_stillborn = Column(Boolean, nullable=True)
    found_dead = Column(Integer, nullable=True)
    euthanized = Column(Integer, nullable=True)
    comment = Column(Text, nullable=True)

    test_system = relationship("TestSystem", back_populates="birth_records")

    __table_args__ = (
        CheckConstraint(
            "(total_birth IS NULL OR total_birth >= 0) "
            "AND (number IS NULL OR number >= 0) "
            "AND (found_dead IS NULL OR found_dead >= 0) "
            "AND (euthanized IS NULL OR euthanized >= 0)",
            name="ck_tms_birth_record_counts_non_negative",
        ),
    )


class CageMovement(BaseModel):
    """A move from one location to another.

    Both ends are nullable: an arrival has no `from` and a departure has no
    `to`, and forcing a placeholder location for either would put fictional
    cages in the catalogue.
    """

    __tablename__ = "tms_cage_movements"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )
    test_system_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tms_test_systems.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    moved_on = Column(Date, nullable=False, index=True)
    move_from_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tms_locations.id", ondelete="SET NULL"),
        nullable=True,
    )
    move_to_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tms_locations.id", ondelete="SET NULL"),
        nullable=True,
    )
    reason = Column(Text, nullable=True)

    test_system = relationship("TestSystem", back_populates="cage_movements")
    move_from = relationship("Location", foreign_keys=[move_from_id], lazy="joined")
    move_to = relationship("Location", foreign_keys=[move_to_id], lazy="joined")


class NotableEvent(BaseModel):
    """Anything worth writing down that is none of the above."""

    __tablename__ = "tms_notable_events"

    company_id = Column(
        UUID(as_uuid=True),
        ForeignKey("companies.id", ondelete="SET NULL"),
        nullable=False,
        index=True,
    )
    test_system_id = Column(
        UUID(as_uuid=True),
        ForeignKey("tms_test_systems.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    occurred_on = Column(Date, nullable=False, index=True)
    notable_event = Column(Text, nullable=False)
    comments = Column(Text, nullable=True)
    recorded_by_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )

    test_system = relationship("TestSystem", back_populates="notable_events")
    recorded_by = relationship("User", foreign_keys=[recorded_by_id])
