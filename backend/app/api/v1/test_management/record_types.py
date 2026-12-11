"""Which of the animal's health-record types a deployment uses.

Not every region keeps every record: the US colony does no TB testing and no
worming, for one (user feedback, 2026-11-19). Each type has its own switch in
the environment, named for what it shows, on unless set to false:

    FEATURE_TB_TEST_TAB=false
    FEATURE_WORMING_TAB=false

A type switched off is not offered on the animal's Veterinary Care tab or in
Veterinary Care's Records, has no line on the clinical history, and takes no
new record through the API. Nothing is deleted: its table and any rows in it
stay, and show again when the switch is put back.

Keyed by the path segment both modules' APIs use for the type.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from core.config import config

#: path → the environment switch (a `core.config.Config` attribute).
RECORD_TYPE_FLAGS: dict[str, str] = {
    "temperatures": "FEATURE_BODY_TEMPERATURE_TAB",
    "blood-work": "FEATURE_BLOOD_COLLECTION_TAB",
    "wormings": "FEATURE_WORMING_TAB",
    "vaccinations": "FEATURE_VACCINATION_TAB",
    "tb-tests": "FEATURE_TB_TEST_TAB",
    "fecal-tests": "FEATURE_FECAL_TAB",
    "procedures": "FEATURE_PROCEDURE_TAB",
    "supplementations": "FEATURE_SUPPLEMENTATION_TAB",
    "veterinary-treatments": "FEATURE_VETERINARY_TREATMENT_TAB",
    "notable-events": "FEATURE_NOTABLE_EVENT_TAB",
    "birth-records": "FEATURE_BIRTH_RECORD_TAB",
    "cage-movements": "FEATURE_CAGE_MOVEMENT_TAB",
    "physical-exams": "FEATURE_PHYSICAL_EXAM_TAB",
    "dental-records": "FEATURE_DENTAL_TAB",
}


def is_enabled(path: str) -> bool:
    """Read at call time, so a test (or a restart with a new environment)
    changes the answer without rebuilding anything."""
    flag = RECORD_TYPE_FLAGS.get(path)
    return flag is not None and bool(getattr(config, flag, True))


def enabled_record_types() -> list[str]:
    return [path for path in RECORD_TYPE_FLAGS if is_enabled(path)]


def _models() -> dict:
    """path → the table that holds the type's records."""
    from . import models

    return {
        "temperatures": models.Temperature,
        "blood-work": models.BloodWork,
        "wormings": models.Worming,
        "vaccinations": models.Vaccination,
        "tb-tests": models.TbTest,
        "fecal-tests": models.FecalTest,
        "procedures": models.AnimalProcedure,
        "supplementations": models.Supplementation,
        "veterinary-treatments": models.VeterinaryTreatment,
        "notable-events": models.NotableEvent,
        "birth-records": models.BirthRecord,
        "cage-movements": models.CageMovement,
        "physical-exams": models.PhysicalExam,
        "dental-records": models.DentalRecord,
    }


def record_types_for(
    db: Session, test_system_id: UUID, *, company_id: UUID
) -> list[str]:
    """The types offered for one animal: the ones this deployment keeps,
    without those its species is not given (Configuration, Species Policies).

    A type the species is not given is still offered for an animal that has
    records of it: a rat vaccinated once keeps its Vaccinations table, and
    unticking a type never hides what was recorded.
    """
    from .models import SpeciesPolicy
    from .services import get_test_system

    animal = get_test_system(db, test_system_id, company_id=company_id)
    offered = enabled_record_types()
    not_given = (
        db.query(SpeciesPolicy.not_applicable_record_types)
        .filter(
            SpeciesPolicy.company_id == company_id,
            SpeciesPolicy.species_id == animal.species_id,
        )
        .scalar()
    ) or []
    if not not_given:
        return offered
    models = _models()

    def has_records(path: str) -> bool:
        model = models[path]
        return (
            db.query(model.id)
            .filter(
                model.company_id == company_id,
                model.test_system_id == test_system_id,
            )
            .first()
            is not None
        )

    return [path for path in offered if path not in not_given or has_records(path)]
