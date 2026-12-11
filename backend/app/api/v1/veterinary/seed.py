"""Seed care types and clinical signs, one set per company.

Idempotent (existing codes/names are left alone) and does not commit — the
caller owns the transaction. Called from `company/services.py::get_or_create`
and backfilled by the module's migration, the same way maintenance seeds its
stages.
"""

from sqlalchemy.orm import Session

from .models import CasePriority, Severity

# code -> (name, icon, color, default priority, sla hours, is_clinical, sequence)
# The addon's eight `care_type` values, in its order. SLA hours restate its
# overdue rule (1 day urgent, 7 days otherwise) per type instead of per
# priority, so a facility can tighten "Emergency" without touching "Grooming".
CARE_TYPE_DEFAULTS: list[
    tuple[str, str, str, str, CasePriority, int | None, bool, int]
] = [
    (
        "checkup",
        "General Checkup",
        "stethoscope",
        "blue",
        CasePriority.medium,
        168,
        True,
        10,
    ),
    (
        "vaccination",
        "Vaccination",
        "syringe",
        "teal",
        CasePriority.medium,
        168,
        False,
        20,
    ),
    ("surgery", "Surgery", "scissors", "violet", CasePriority.high, 72, True, 30),
    ("dental", "Dental Care", "smile", "cyan", CasePriority.medium, 168, True, 40),
    ("grooming", "Grooming", "sparkles", "pink", CasePriority.low, 168, False, 50),
    ("emergency", "Emergency Care", "siren", "red", CasePriority.urgent, 4, True, 60),
    (
        "laboratory",
        "Laboratory Tests",
        "flask-conical",
        "amber",
        CasePriority.medium,
        72,
        False,
        70,
    ),
    ("other", "Other", "clipboard-list", "slate", CasePriority.medium, 168, False, 80),
]

# name -> (category, default severity, is_critical)
CLINICAL_SIGN_DEFAULTS: list[tuple[str, str, Severity, bool]] = [
    ("Hunched posture", "general", Severity.moderate, False),
    ("Lethargic / reduced activity", "behaviour", Severity.moderate, False),
    ("Not eating", "gi", Severity.moderate, False),
    ("Not drinking", "gi", Severity.moderate, False),
    ("Weight loss", "general", Severity.moderate, False),
    ("Dehydration", "general", Severity.moderate, False),
    ("Diarrhoea", "gi", Severity.mild, False),
    ("Vomiting", "gi", Severity.moderate, False),
    ("Rough / unkempt coat", "skin", Severity.mild, False),
    ("Alopecia", "skin", Severity.mild, False),
    ("Wound / laceration", "skin", Severity.moderate, False),
    ("Swelling / mass", "skin", Severity.moderate, False),
    ("Nasal / ocular discharge", "respiratory", Severity.mild, False),
    ("Laboured breathing", "respiratory", Severity.severe, False),
    ("Lameness", "musculoskeletal", Severity.moderate, False),
    ("Head tilt / circling", "neuro", Severity.severe, False),
    ("Self-injurious behaviour", "behaviour", Severity.moderate, False),
    ("Bleeding", "general", Severity.severe, False),
    ("Seizure", "neuro", Severity.severe, True),
    ("Moribund / unresponsive", "general", Severity.severe, True),
]


def seed_veterinary_for_company(db: Session, company_id) -> None:
    from .models import VetCareType, VetClinicalSign

    existing_codes = {
        code
        for (code,) in db.query(VetCareType.code).filter(
            VetCareType.company_id == company_id
        )
    }
    for (
        code,
        name,
        icon,
        color,
        priority,
        sla,
        clinical,
        sequence,
    ) in CARE_TYPE_DEFAULTS:
        if code in existing_codes:
            continue
        db.add(
            VetCareType(
                company_id=company_id,
                code=code,
                name=name,
                icon=icon,
                color=color,
                default_priority=priority,
                sla_hours=sla,
                is_clinical=clinical,
                sequence=sequence,
                active=True,
            )
        )

    existing_signs = {
        name
        for (name,) in db.query(VetClinicalSign.name).filter(
            VetClinicalSign.company_id == company_id
        )
    }
    for index, (name, category, severity, critical) in enumerate(
        CLINICAL_SIGN_DEFAULTS
    ):
        if name in existing_signs:
            continue
        db.add(
            VetClinicalSign(
                company_id=company_id,
                name=name,
                category=category,
                default_severity=severity,
                is_critical=critical,
                sequence=(index + 1) * 10,
                active=True,
            )
        )
